import anthropic
import json
import os
from pathlib import Path
from dotenv import load_dotenv
from langfuse.decorators import observe, langfuse_context

load_dotenv()
client = anthropic.Anthropic(api_key=os.getenv("ANTHROPIC_API_KEY"))

@observe()
def extract_agent(email_data):
    langfuse_context.update_current_observation(
        input={"email_data": email_data},
        metadata={"agent": "extract"}
    )
    
    response = client.messages.create(
        model="claude-sonnet-4-20250514",
        max_tokens=2000,
        messages=[{
            "role": "user",
            "content": f"Extract person info from email. Return JSON:\n{json.dumps(email_data)}"
        }]
    )
    content = response.content[0].text
    
    if "```json" in content:
        content = content.split("```json")[1].split("```")[0]
    result = json.loads(content)
    
    langfuse_context.update_current_observation(output=result)
    return result

@observe()
def plan_agent(form_image_path, extracted_data):
    with open(form_image_path, "rb") as f:
        import base64
        from PIL import Image
        img = Image.open(form_image_path)
        img_width, img_height = img.size
        image_data = base64.b64encode(open(form_image_path, "rb").read()).decode()
    
    langfuse_context.update_current_observation(
        input={"image_size": f"{img_width}x{img_height}", "extracted_data": extracted_data},
        metadata={"agent": "plan"}
    )
    
    response = client.messages.create(
        model="claude-sonnet-4-20250514",
        max_tokens=8000,
        messages=[{
            "role": "user",
            "content": [
                {"type": "image", "source": {"type": "base64", "media_type": "image/jpeg", "data": image_data}},
                {"type": "text", "text": f"""Analyze this Bill of Sale form and fill ALL fields.

Available data from email: {json.dumps(extracted_data)}

For EVERY field in the form:
1. Identify exact pixel coordinates (x, y, width, height)
2. Use available data if it matches
3. If no data available, generate realistic random values

Generate realistic data for missing info.

Return JSON array: [{{"name": "field_name", "label": "field_label", "x": pixel_x, "y": pixel_y, "width": pixel_width, "height": pixel_height, "value": "actual_value"}}]

Fill EVERY field you see."""}
            ]
        }]
    )
    content = response.content[0].text
    
    if "```json" in content:
        content = content.split("```json")[1].split("```")[0]
    result = json.loads(content)
    
    langfuse_context.update_current_observation(output={"fields_count": len(result)})
    return result
