from playwright.sync_api import sync_playwright
import anthropic
import json
import os
from pathlib import Path
from dotenv import load_dotenv
import base64
import fitz

load_dotenv()
client = anthropic.Anthropic(api_key=os.getenv("ANTHROPIC_API_KEY"))

class BrowserAgent:
    def __init__(self):
        self.playwright = None
        self.browser = None
        self.page = None
    
    def start(self):
        self.playwright = sync_playwright().start()
        self.browser = self.playwright.chromium.launch(headless=False)
        self.page = self.browser.new_page()
    
    def load_pdf_as_html(self, pdf_path):
        doc = fitz.open(pdf_path)
        page = doc[0]
        pix = page.get_pixmap(dpi=150)
        img_path = Path("pdf_image.png")
        pix.save(img_path)
        
        html = f"""
        <html>
        <body style="margin:0;padding:0;">
            <div style="position:relative;width:{pix.width}px;height:{pix.height}px;">
                <img src="file://{img_path.absolute()}" style="position:absolute;top:0;left:0;">
                <div id="form-overlay" style="position:absolute;top:0;left:0;width:100%;height:100%;"></div>
            </div>
            <script>
                window.addField = function(x, y, value) {{
                    const input = document.createElement('input');
                    input.style.position = 'absolute';
                    input.style.left = x + 'px';
                    input.style.top = y + 'px';
                    input.style.fontSize = '12px';
                    input.style.border = 'none';
                    input.style.background = 'transparent';
                    input.value = value;
                    document.getElementById('form-overlay').appendChild(input);
                }};
            </script>
        </body>
        </html>
        """
        
        html_path = Path("temp_form.html")
        html_path.write_text(html)
        self.page.goto(f"file://{html_path.absolute()}")
        doc.close()
    
    def screenshot(self):
        return self.page.screenshot()
    
    def plan_fields(self, screenshot_bytes, extracted_data):
        img_b64 = base64.b64encode(screenshot_bytes).decode()
        
        response = client.messages.create(
            model="claude-sonnet-4-20250514",
            max_tokens=4000,
            messages=[{
                "role": "user",
                "content": [
                    {"type": "image", "source": {"type": "base64", "media_type": "image/png", "data": img_b64}},
                    {"type": "text", "text": f"""Find ALL blank fields in this Bill of Sale form.

Data: {json.dumps(extracted_data)}

For each field, provide pixel coordinates and value.
Generate realistic data for missing info.

Return JSON: [{{"x": pixel_x, "y": pixel_y, "value": "text"}}]

Find all fields."""}
                ]
            }]
        )
        content = response.content[0].text
        if "```" in content:
            content = content.split("```")[1]
            if content.startswith("json"):
                content = content[4:]
            content = content.split("```")[0]
        return json.loads(content.strip())
    
    def fill_field(self, x, y, value):
        self.page.evaluate(f"window.addField({x}, {y}, '{value}')")
    
    def save_pdf(self, output_path):
        self.page.pdf(path=str(output_path))
    
    def close(self):
        Path("temp_form.html").unlink(missing_ok=True)
        Path("pdf_image.png").unlink(missing_ok=True)
        if self.browser:
            self.browser.close()
        if self.playwright:
            self.playwright.stop()
