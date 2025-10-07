# PDF Form Filler

agent for filling PDF forms.

## Setup

```bash
pip install -r requirements.txt
```

## Usage

```bash
python browser_filler.py [email.json] [form.pdf] [output.pdf]
```

Example:
```bash
python browser_filler.py hard-pdf-data.json easy-pdf.pdf output/filled.pdf
```

## Files

- `browser_filler.py` - Main entry point 
- `agents.py` - Extract & Plan agents 
- `browser_agent.py` - Browser automation

## How It Works

1. **Extract Agent**: Gets data from pdf
2. **Detects PDF type**: Fillable vs scanned
3. **Plan Agent**: For fillable PDFs, maps data to field names
4. **Execute**: Fills using PyMuPDF widget API
5. **Langfuse**: Tracks all LLM calls for observability

