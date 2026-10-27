"""
Data ingestion endpoints: upload a transactions file, list processed
datasets, and fetch a dataset summary.
"""
from datetime import datetime, timezone
from typing import List

from fastapi import APIRouter, Depends, File, Request, UploadFile, status

from app.config import Settings, get_settings
from app.models.schemas import DatasetSummaryResponse, UploadResponse
from app.dependencies import permissions
from app.dependencies.security import enforce_organization, get_current_user
from app.core.exceptions import DatasetNotFoundError
from app.services import dataset_store
from app.services.file_validation import validate_and_parse_upload
from app.services.preprocessing import preprocess_transactions
from app.services.secure_upload_service import validate_content_size, validate_filename
from app.logging_config import get_logger

logger = get_logger(__name__)
router = APIRouter(tags=["Data Ingestion"])


def _preview_rows(df, n: int = 5) -> List[dict]:
    preview_df = df.head(n).copy()
    for col in preview_df.columns:
        if preview_df[col].dtype.kind == "M":  # datetime64
            preview_df[col] = preview_df[col].dt.strftime("%Y-%m-%d")
    return preview_df.where(preview_df.notna(), None).to_dict(orient="records")


@router.post(
    "/upload",
    response_model=UploadResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Upload a financial transactions file (CSV/Excel)",
)
async def upload_transactions(
    file: UploadFile = File(..., description="CSV or Excel file of transactions"),
    request: Request = None,
    user=Depends(get_current_user),
    settings: Settings = Depends(get_settings),
) -> UploadResponse:
    permissions.require(user, "data.import", "Your role cannot import data.")
    filename = validate_filename(file.filename, request=request, settings=settings)
    content = await file.read()
    validate_content_size(content, settings, request=request)
    logger.info("Received upload request: filename='%s', size=%d bytes", filename, len(content))

    raw_df, extension = validate_and_parse_upload(content, filename, settings)
    clean_df, quality_report = preprocess_transactions(raw_df)

    meta = dataset_store.save_dataset(
        clean_df,
        original_filename=filename,
        settings=settings,
        extra_meta={"file_type": extension, "quality_report": quality_report.model_dump(), "organization_id": user.get("organization_id"), "uploaded_by": user.get("email")},
    )

    from app.imports.service import ensure_transactions
    ensure_transactions(settings, meta["dataset_id"])

    return UploadResponse(
        dataset_id=meta["dataset_id"],
        original_filename=filename,
        file_type=extension,
        uploaded_at=datetime.fromisoformat(meta["uploaded_at"]),
        quality_report=quality_report,
        preview=_preview_rows(clean_df),
        processed_file_path=str(settings.PROCESSED_DIR / f"{meta['dataset_id']}.csv"),
    )


@router.get(
    "/datasets",
    summary="List all processed datasets",
)
def list_datasets(settings: Settings = Depends(get_settings), user=Depends(get_current_user)) -> List[dict]:
    # Only this organisation's datasets. Legacy files with no owner are never shown.
    datasets = dataset_store.list_for_organisation(user.get("organization_id"), settings)
    return sorted(datasets, key=lambda m: m.get("uploaded_at", ""), reverse=True)


@router.get(
    "/datasets/{dataset_id}",
    response_model=DatasetSummaryResponse,
    summary="Get a summary + preview of a processed dataset",
)
def get_dataset(dataset_id: str, settings: Settings = Depends(get_settings), user=Depends(get_current_user), request: Request = None) -> DatasetSummaryResponse:
    meta = dataset_store.load_dataset_meta(dataset_id, settings)
    if not meta.get("organization_id"):
        raise DatasetNotFoundError(f"No dataset found with id '{dataset_id}'.")
    enforce_organization(meta.get("organization_id"), user, request)
    df = dataset_store.load_dataset_df(dataset_id, settings)
    return DatasetSummaryResponse(
        dataset_id=dataset_id,
        original_filename=meta["original_filename"],
        uploaded_at=datetime.fromisoformat(meta["uploaded_at"]),
        row_count=len(df),
        columns=list(df.columns),
        preview=_preview_rows(df),
        quality_report=meta.get("quality_report"),
        uploaded_by=meta.get("uploaded_by"),
    )
