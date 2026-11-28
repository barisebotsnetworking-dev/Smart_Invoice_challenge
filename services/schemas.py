from pydantic import BaseModel, Field
from typing import List, Optional, Literal

ReadabilityStatus = Literal["clear", "uncertain", "missing"]
DocCategory = Literal["invoice", "credit_note", "statement_or_other"]


class ExtractedTextField(BaseModel):
    value: Optional[str] = Field(None, description="Normalized value, or null if absent. Never guess.")
    raw_text: Optional[str] = Field(None, description="Exact characters printed on the document")
    readability: ReadabilityStatus
    source_quote: Optional[str] = Field(None, description="Short verbatim snippet from the document")


class ExtractedMoneyField(BaseModel):
    normalized: Optional[str] = Field(None, description="Strict dot-decimal string e.g. '1140.00', no symbols")
    raw_text: Optional[str] = Field(None, description="Exact printed monetary text e.g. '1.140,00' or '£1,450.00'")
    readability: ReadabilityStatus
    source_quote: Optional[str] = None


class LineItemExtraction(BaseModel):
    description: str
    quantity: Optional[str] = Field(None, description="Dot-decimal string e.g. '0.125' or '2'")
    unit_price: Optional[str] = Field(None, description="Dot-decimal string")
    line_total_normalized: Optional[str] = None
    line_total_raw: Optional[str] = None
    readability: ReadabilityStatus


class InvoiceExtractionSchema(BaseModel):
    document_category: DocCategory
    document_type_label: str
    vendor_name: ExtractedTextField
    vendor_tax_id: ExtractedTextField
    invoice_number: ExtractedTextField
    po_number: ExtractedTextField
    invoice_date: ExtractedTextField
    due_date: ExtractedTextField
    currency: Optional[str] = Field(None, description="3-letter ISO code if printed, else null")
    line_items: List[LineItemExtraction]
    subtotal: ExtractedMoneyField
    tax_amount: ExtractedMoneyField
    discount_amount: ExtractedMoneyField
    total_amount: ExtractedMoneyField
    has_handwritten_notes: bool = False
    document_quality: Literal["high", "medium", "poor"]
