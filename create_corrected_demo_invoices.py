from pathlib import Path
from reportlab.lib.pagesizes import A4
from reportlab.pdfgen import canvas
from reportlab.lib.units import mm
OUT=Path(__file__).resolve().parent / "demo_invoices_corrected"; OUT.mkdir(parents=True, exist_ok=True)
def make(path,vendor,no,date,gstin,sub,cgst,sgst,total,item):
 c=canvas.Canvas(str(path),pagesize=A4); w,h=A4; c.setTitle(path.stem)
 c.setFont('Helvetica-Bold',24); c.drawString(25*mm,h-30*mm,'ACADEMIC DEMO INVOICE')
 c.setFont('Helvetica',9); c.drawString(25*mm,h-38*mm,'Synthetic project fixture - not a real commercial invoice')
 c.setStrokeColorRGB(.1,.35,.35); c.line(25*mm,h-44*mm,w-25*mm,h-44*mm)
 c.setFont('Helvetica-Bold',13); c.drawString(25*mm,h-60*mm,vendor); c.setFont('Helvetica',10)
 y=h-68*mm
 for line in [f'GSTIN: {gstin}','Address: 12 Demo Business Park, Bengaluru, Karnataka',f'Invoice Number: {no}',f'Invoice Date: {date}','Currency: INR']:
  c.drawString(25*mm,y,line); y-=6*mm
 c.setFont('Helvetica-Bold',11); c.drawString(25*mm,h-112*mm,'Description'); c.drawString(145*mm,h-112*mm,'Amount (INR)'); c.line(25*mm,h-115*mm,w-25*mm,h-115*mm)
 c.setFont('Helvetica',11); c.drawString(25*mm,h-128*mm,item); c.drawRightString(w-25*mm,h-128*mm,f'{sub:,.2f}')
 y=h-155*mm
 for label,val in [('Subtotal',sub),('CGST',cgst),('SGST',sgst)]: c.drawString(120*mm,y,label); c.drawRightString(w-25*mm,y,f'{val:,.2f}'); y-=8*mm
 c.setFont('Helvetica-Bold',13); c.drawString(120*mm,y,'TOTAL'); c.drawRightString(w-25*mm,y,f'{total:,.2f}')
 c.setFont('Helvetica',9); c.drawString(25*mm,35*mm,'Demo fixture for AI Finance Co-Pilot academic demonstration.'); c.drawString(25*mm,29*mm,'Consult qualified professionals for actual accounting or tax decisions.'); c.save()
make(OUT/'invoice_01_normal_demo_corrected.pdf','Acme Cloud Services Pvt Ltd','ACME-DEMO-101','2025-01-15','29ABCDE1234F1Z5',10000,900,900,11800,'Cloud accounting software subscription')
make(OUT/'invoice_02_reconciliation_demo_corrected.pdf','Beta Industries Pvt Ltd','BETA-DEMO-202','2025-01-09','29BCDEF2345G1Z6',98480.91,8863.29,8863.29,116207.49,'Professional services and implementation')
make(OUT/'invoice_03_duplicate_demo_corrected.pdf','Acme Cloud Services Pvt Ltd','ACME-DEMO-101','2025-01-15','29ABCDE1234F1Z5',10000,900,900,11800,'Cloud accounting software subscription')
print('\n'.join(str(p) for p in sorted(OUT.glob('*.pdf'))))
