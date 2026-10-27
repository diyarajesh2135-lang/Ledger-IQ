"""
Data ingestion endpoints: upload a transactions file, list processed
datasets, and fetch a dataset summary.
"""
from datetime import datetime, timezone
from typing import List

from fastapi import APIRouter, Depends, File, UploadFile, status, HTTPException

from app.config import Settings, get_settings
from app.dependencies.security import get_optional_user
from app.models.schemas import DatasetSummaryResponse, UploadResponse
from app.services import dataset_store
from app.services.file_validation import validate_and_parse_upload
from app.services.preprocessing import preprocess_transactions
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
    settings: Settings = Depends(get_settings),
    user=Depends(get_optional_user),
) -> UploadResponse:
    content = await file.read()
    logger.info("Received upload request: filename='%s', size=%d bytes", file.filename, len(content))

    raw_df, extension = validate_and_parse_upload(content, file.filename, settings)
    clean_df, quality_report = preprocess_transactions(raw_df)

    meta = dataset_store.save_dataset(
        clean_df,
        original_filename=file.filename,
        settings=settings,
        extra_meta={"file_type": extension, "quality_report": quality_report.model_dump(), "organization_id": user.get("organization_id") if user else None, "uploaded_by": user.get("user_id") if user else None},
    )

    return UploadResponse(
        dataset_id=meta["dataset_id"],
        original_filename=file.filename,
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
def list_datasets(settings: Settings = Depends(get_settings), user=Depends(get_optional_user)) -> List[dict]:
    return [item for item in dataset_store.list_datasets(settings) if dataset_store.belongs_to_organization(item, user.get("organization_id") if user else None)]


@router.get(
    "/datasets/{dataset_id}",
    response_model=DatasetSummaryResponse,
    summary="Get a summary + preview of a processed dataset",
)
def get_dataset(dataset_id: str, settings: Settings = Depends(get_settings), user=Depends(get_optional_user)) -> DatasetSummaryResponse:
    meta = dataset_store.load_dataset_meta(dataset_id, settings)
    if user and not dataset_store.belongs_to_organization(meta, user.get("organization_id")):
        raise HTTPException(status_code=404, detail="Resource not found.")
    df = dataset_store.load_dataset_df(dataset_id, settings)
    return DatasetSummaryResponse(
        dataset_id=dataset_id,
        original_filename=meta["original_filename"],
        uploaded_at=datetime.fromisoformat(meta["uploaded_at"]),
        row_count=len(df),
        columns=list(df.columns),
        preview=_preview_rows(df),
    )
