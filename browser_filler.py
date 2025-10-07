import fitz
import json
from pathlib import Path
import anthropic
import os
import base64
from dotenv import load_dotenv
from langfuse import get_client
from PIL import Image
import io

load_dotenv()
client = anthropic.Anthropic(api_key=os.getenv("ANTHROPIC_API_KEY"))
langfuse = get_client()

def preprocess_form(doc, page, trace):
    """Extract OCR text + PDF widgets, feed to Claude for structured extraction"""
    span = trace.start_span(name="preprocess_form")
    
    # Extract OCR text
    ocr_text = page.get_text()
    
    # Extract PDF widgets
    widgets = list(page.widgets())
    widget_data = [{"name": w.field_name, "type": w.field_type, "rect": list(w.rect)} for w in widgets]
    
    # Convert page to high-res image for multimodal context
    pix = page.get_pixmap(matrix=fitz.Matrix(3, 3))
    img_bytes = pix.tobytes("png")
    img_data = base64.b64encode(img_bytes).decode()
    img_width, img_height = pix.width, pix.height
    
    span.update(input={"ocr_length": len(ocr_text), "widgets_count": len(widgets), "image_size": f"{img_width}x{img_height}"})
    
    # Feed both OCR + widgets to Claude Sonnet 4 for structured extraction
    response = client.messages.create(
        model="claude-sonnet-4-20250514",
        max_tokens=8000,
        messages=[{
            "role": "user",
            "content": [
                {"type": "image", "source": {"type": "base64", "media_type": "image/png", "data": img_data}},
                {"type": "text", "text": f"""Extract ALL fillable form fields from this PDF image.

Image dimensions: {img_width}x{img_height} pixels

OCR Text (for context):
{ocr_text[:2000]}

PDF Widgets (if any):
{json.dumps(widget_data)}

For EACH blank field/box you see:
1. Identify the EXACT pixel coordinates where text should be placed
2. Give precise bounding box: top-left (x,y) and dimensions (width, height)
3. Identify what type of data should go there from the label

Return JSON array:
[{{"name": "descriptive_field_name", "label": "field label from form", "x": pixel_x, "y": pixel_y, "width": pixel_width, "height": pixel_height}}]

Be PRECISE with coordinates. The image is {img_width}x{img_height} pixels."""}
            ]
        }]
    )
    
    content = response.content[0].text
    if "```json" in content:
        content = content.split("```json")[1].split("```")[0]
    
    fields = json.loads(content.strip())
    span.update(output={"fields_count": len(fields)})
    span.end()
    
    return fields, img_data, (img_width, img_height)

def agent_fill(doc, page, fields, img_data, img_size, output_path, trace):
    """Use Claude to fill the form with multimodal context"""
    span = trace.start_span(name="agent_fill")
    
    # Get widgets for fillable PDFs
    widgets = {w.field_name: w for w in page.widgets()}
    
    span.update(input={"fields_count": len(fields), "widgets_available": len(widgets)})
    
    # Generate values using Claude with multimodal context
    response = client.messages.create(
        model="claude-sonnet-4-20250514",
        max_tokens=8000,
        messages=[{
            "role": "user",
            "content": [
                {"type": "image", "source": {"type": "base64", "media_type": "image/png", "data": img_data}},
                {"type": "text", "text": f"""Fill this Bill of Sale form with realistic California vehicle transaction data.

Fields to fill:
{json.dumps(fields, indent=2)}

Generate realistic California values for EACH field:
- Vehicle IDs should look like real VINs (17 chars)
- Names should be realistic full names
- Addresses should be real CA cities
- Dates in MM/DD/YYYY format
- Prices should be reasonable for vehicles
- Phone numbers in (XXX) XXX-XXXX format
- CA license plates format: 8ABC123
- Dealer IDs start with D

Return JSON mapping field names to values: {{"field_name": "value"}}"""}
            ]
        }]
    )
    
    content = response.content[0].text
    if "```json" in content:
        content = content.split("```json")[1].split("```")[0]
    
    values = json.loads(content.strip())
    
    filled = 0
    img_width, img_height = img_size
    
    # Fill widgets if available (fillable PDFs)
    if widgets:
        # For fillable PDFs, use widget names directly
        widget_names = list(widgets.keys())
        
        # Ask Claude to map values to actual widget names
        map_response = client.messages.create(
            model="claude-sonnet-4-20250514",
            max_tokens=4000,
            messages=[{
                "role": "user",
                "content": f"""Map the filled values to actual PDF widget field names.

Widget names: {json.dumps(widget_names)}
Filled values: {json.dumps(values)}

Return JSON mapping widget names to values: {{"widget_name": "value"}}"""
            }]
        )
        
        map_content = map_response.content[0].text
        if "```json" in map_content:
            map_content = map_content.split("```json")[1].split("```")[0]
        
        widget_values = json.loads(map_content.strip())
        
        for widget_name, value in widget_values.items():
            if widget_name in widgets:
                widgets[widget_name].field_value = str(value)
                widgets[widget_name].update()
                filled += 1
                print(f"Filled widget '{widget_name}' = '{value}'")
    else:
        # For scanned PDFs, draw text as graphics overlay
        scale_x = page.rect.width / img_width
        scale_y = page.rect.height / img_height
        
        for field in fields:
            name = field.get("name")
            if name in values:
                x, y, w, h = field["x"], field["y"], field["width"], field["height"]
                
                # Convert image pixels to PDF points
                pdf_x = x * scale_x
                pdf_y = y * scale_y + (h * scale_y)  # Adjust y to baseline
                pdf_h = h * scale_y
                
                # Calculate font size
                fontsize = max(8, min(int(pdf_h * 0.6), 10))
                
                # Insert text using insert_text (more reliable for scanned PDFs)
                rc = page.insert_text(
                    (pdf_x, pdf_y),
                    str(values[name]),
                    fontsize=fontsize,
                    fontname="helv",
                    color=(0, 0, 0)
                )
                
                if rc >= 0:
                    filled += 1
                    print(f"Filled '{name}' = '{values[name]}' at ({int(pdf_x)}, {int(pdf_y)})")
                else:
                    print(f"Failed to fill '{name}'")
    
    doc.save(output_path)
    doc.close()
    
    span.update(output={"filled_count": filled})
    span.end()
    return filled

def fill_pdf_with_browser(pdf_path, output_path):
    trace = langfuse.start_span(name="fill_pdf_form")
    
    doc = fitz.open(pdf_path)
    page = doc[0]
    
    # Preprocessing: OCR + widgets → Claude
    fields, img_data, img_size = preprocess_form(doc, page, trace)
    print(f"Extracted {len(fields)} fields from {img_size[0]}x{img_size[1]} image")
    
    # Agent fill with multimodal context
    result = agent_fill(doc, page, fields, img_data, img_size, output_path, trace)
    
    trace.update(output={"filled_count": result})
    trace.end()
    langfuse.flush()
    return result

if __name__ == "__main__":
    import sys
    
    pdf = sys.argv[1] if len(sys.argv) > 1 else "output/easy.pdf"
    
    pdf_path = Path(pdf)
    output = sys.argv[2] if len(sys.argv) > 2 else str(pdf_path.parent / f"{pdf_path.stem}_filled{pdf_path.suffix}")
    
    count = fill_pdf_with_browser(pdf, output)
    print(f"Filled {count} fields -> {output}")
