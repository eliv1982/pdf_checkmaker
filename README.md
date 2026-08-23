# PDF Checkmaker

Small CLI utility that generates PDF documents from CSV/JSON data using Jinja2 HTML templates and WeasyPrint. Pick a data file, template, and record — the script renders HTML and saves a PDF to `output/`.

Works for invoices, order summaries, product catalogs, or any custom document you model with a template.

---

## Preview

![Generated invoice example](assets/invoice-modern-preview.png)

Example generated from the tracked CSV sample using the modern invoice template.

---

## Quick start

```bash
git clone <repository-url>
cd pdf_checkmaker

python -m venv venv
# Windows:  venv\Scripts\activate
# macOS/Linux: source venv/bin/activate

pip install -r requirements.txt
python pdf_checkmaker.py
```

The script lists files in `data/` and `templates/`, prompts for selections, validates input, writes a timestamped PDF to `output/`, and tries to open it in the default viewer.

---

## Project structure

```
pdf_checkmaker/
├── pdf_checkmaker.py       # CLI entry point
├── requirements.txt
├── README.md
├── assets/                 # Portfolio preview image
│   └── invoice-modern-preview.png
├── tests/
│   └── test_pdf_checkmaker.py
├── data/                   # CSV and JSON input (sample files included)
├── templates/              # HTML + Jinja2 templates
└── output/                 # Generated PDFs (gitignored)
```

---

## Requirements

- **Python 3.10+** (runtime-tested on Python 3.12, Windows only — see platform notes below)
- **pandas** — CSV reading (falls back to stdlib `csv` if pandas fails)
- **Jinja2** — template rendering with HTML auto-escaping and `StrictUndefined` (a typo'd template variable fails loudly instead of rendering blank)
- **WeasyPrint** — HTML → PDF

Install: `pip install -r requirements.txt`

### WeasyPrint system dependencies

- **Python 3.10+** — runtime-verified on Python 3.12, Windows only in this audit
- Install packages: `pip install -r requirements.txt`
- **WeasyPrint may require native/system libraries** depending on platform and version (including WeasyPrint 66 from `requirements.txt`)
- On **Windows**, Python usage often needs Pango and related native dependencies — see the [WeasyPrint installation docs](https://doc.courtbouillon.org/weasyprint/stable/first_steps.html) (including MSYS2-based setup where applicable)
- On **macOS** and **Linux**, system packages (e.g. Pango, Cairo) may be required depending on your environment
- **macOS/Linux have not been runtime-verified** in this audit

---

## Input data format

Each row/object represents one line item. Records with the same `invoice_id` belong to one document.

### Required fields

| Field | Description |
|-------|-------------|
| `invoice_id` | Document / order identifier (non-empty on every row) |
| `product_name`, `name`, or `product` | Line item title (at least one, non-empty) |
| `price` | Unit price (≥ 0; integer, decimal, or comma decimal) |
| `qty` | Quantity (≥ 0) |

Optional: `sku` and any extra columns your template reads.

The script validates all rows before rendering, computes totals with `Decimal` arithmetic, and passes `invoice_id`, `items`, `total`, `date`, and `payment_terms` to the template.

### Monetary calculation

All money is calculated once, in Python, using `Decimal` with `ROUND_HALF_UP` — templates never multiply price × qty themselves, they only display precomputed strings. Each line total is `price × qty` rounded HALF_UP to 2 decimals, and the document total is the **sum of those same rounded line totals**, so the sum of the amounts printed on the PDF always equals the printed total (no float drift, no rounding contradictions).

`qty` is quantity, not money: its input precision is preserved as-is (a value like `0.004` stays `0.004`, it is never rounded to `0.00`). Negative quantities are rejected; zero is allowed (e.g. for placeholder/free lines).

**CSV example** (`data/invoices.csv`):

```csv
invoice_id,product_name,price,qty
INV-001,Товар А,100.50,2
INV-001,Товар Б,250.00,1
```

**JSON example** (`data/orders.json`):

```json
[
  {"invoice_id": "ORD-101", "product_name": "Стол офисный", "price": 4500, "qty": 1},
  {"invoice_id": "ORD-101", "product_name": "Стул", "price": 1200, "qty": 2}
]
```

---

## Templates

Built-in examples:

| Template | Purpose |
|----------|---------|
| `invoice_classic.html` | Classic invoice layout |
| `invoice_logo.html` | Invoice with demo company block |
| `invoice_modern.html` | Modern card-style invoice |
| `order_detailed.html` | Order line-item summary |
| `product_catalog.html` | Catalog-style listing |

Add `.html` files to `templates/` — they appear in the menu automatically. Templates must stay inside `templates/`; user data is HTML-escaped on output.

Template variables: `invoice_id`, `items`, `total`, `date`, `payment_terms`.

---

## Output files

PDFs are written to `output/` as:

```text
invoice_<invoice_id>_<YYYYMMDD_HHMMSS>.pdf
```

`invoice_id` is sanitized for safe filenames; output always stays inside `output/`. If the resulting path already exists (repeated generation in the same second, or two different IDs sanitizing to the same filename), a readable `_2`, `_3`, ... suffix is appended instead of silently overwriting the existing PDF.

---

## Validation and limitations

- Empty files, missing `invoice_id`, empty IDs, missing names/prices/qty, negative amounts, NaN/Infinity, and malformed numbers are rejected with explicit errors.
- JSON must be a list of objects.
- Returns/credits (negative lines) are not supported.
- Interactive CLI only — no web UI, database, or batch mode.
- Cyrillic text uses DejaVu Sans / system fallbacks via WeasyPrint CSS.

---

## Tests

```bash
python -m unittest discover -s tests -v
```

Unit tests cover parsing, validation, Decimal money/quantity precision, product-name normalization, JSON/CSV input validation, output-filename collisions, HTML escaping, `StrictUndefined` template errors, viewer-open reporting, and (when WeasyPrint is available) one smoke PDF render.

---

## Platform notes

- **Windows**: runtime-tested for PDF generation (Python 3.12).
- **macOS / Linux**: code paths use `pathlib` and `webbrowser`, which are cross-platform; not runtime-tested on these OSes in this project.
