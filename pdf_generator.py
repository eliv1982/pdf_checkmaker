#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Генератор PDF-счетов по данным из CSV/JSON и HTML-шаблонам.
Создаёт директории, сканирует файлы, позволяет выбрать данные и шаблон,
извлекает позиции заказа по invoice_id, подставляет в Jinja2-шаблон и генерирует PDF-счёт через WeasyPrint.
"""

import csv
import json
import os
import sys
import webbrowser
from datetime import datetime
from pathlib import Path

# Проверка зависимостей при импорте
try:
    import pandas as pd
except ImportError:
    print("Ошибка: не установлена библиотека pandas. Выполните: pip install pandas")
    sys.exit(1)
try:
    from jinja2 import Environment, FileSystemLoader, select_autoescape
except ImportError:
    print("Ошибка: не установлена библиотека Jinja2. Выполните: pip install Jinja2")
    sys.exit(1)
try:
    from weasyprint import HTML, CSS
    try:
        from weasyprint.text.fonts import FontConfiguration
    except ImportError:
        from weasyprint.fonts import FontConfiguration
except ImportError:
    print("Ошибка: не установлена библиотека WeasyPrint. Выполните: pip install WeasyPrint")
    sys.exit(1)


# --- Константы и пути (кроссплатформенно) ---
BASE_DIR = Path(__file__).resolve().parent
DATA_DIR = BASE_DIR / "data"
TEMPLATES_DIR = BASE_DIR / "templates"
OUTPUT_DIR = BASE_DIR / "output"

# Поле идентификатора заказа (обязательное в данных; по нему формируется счёт)
INVOICE_ID_FIELD = "invoice_id"

# Текст порядка и срока оплаты для шаблонов счёта
PAYMENT_TERMS = "Оплата в течение 5 банковских дней. Порядок оплаты: предоплата 100% по реквизитам, указанным в счёте."

# CSS для поддержки кириллицы (DejaVu Sans / Roboto и fallback)
CYRILLIC_CSS = """
@font-face {
    font-family: 'DejaVu Sans';
    src: local('DejaVu Sans'), local('DejaVu Sans Regular');
}
* {
    font-family: 'DejaVu Sans', 'Roboto', 'Liberation Sans', Arial, sans-serif;
}
"""


def ensure_directories():
    """Создаёт директории data, templates, output, если их нет."""
    for directory in (DATA_DIR, TEMPLATES_DIR, OUTPUT_DIR):
        directory.mkdir(parents=True, exist_ok=True)


def scan_data_files():
    """
    Сканирует ./data и возвращает списки путей к .csv и .json.
    Возвращает: (list_csv, list_json) — пути как Path.
    """
    csv_files = sorted(DATA_DIR.glob("*.csv"))
    json_files = sorted(DATA_DIR.glob("*.json"))
    return csv_files, json_files


def scan_templates():
    """Сканирует ./templates и возвращает отсортированный список .html файлов."""
    return sorted(TEMPLATES_DIR.glob("*.html"))


def print_separator(title=None):
    """Печатает разделитель и опционально заголовок."""
    line = "=" * 50
    if title:
        print(f"\n{line}\n  {title}\n{line}")
    else:
        print(f"\n{line}")


def read_data_file(file_path):
    """
    Читает файл данных: CSV — с помощью pandas (альтернатива: стандартный модуль csv),
    JSON — стандартной библиотекой json.
    Возвращает список словарей. При ошибке выбрасывает исключение.
    """
    suffix = file_path.suffix.lower()
    if suffix == ".csv":
        # CSV: pandas (при наличии) или стандартный модуль csv
        try:
            df = pd.read_csv(file_path, encoding="utf-8")
            return df.to_dict(orient="records")
        except Exception:
            with open(file_path, "r", encoding="utf-8", newline="") as f:
                return list(csv.DictReader(f))
    if suffix == ".json":
        with open(file_path, "r", encoding="utf-8") as f:
            data = json.load(f)
        if not isinstance(data, list):
            raise ValueError("JSON должен содержать список объектов (list of dicts)")
        return data
    raise ValueError(f"Неподдерживаемый формат: {suffix}")


def get_invoice_id_field_name(records):
    """
    Проверяет наличие поля invoice_id (точно такое имя).
    Возвращает имя поля при успехе; при отсутствии — None.
    """
    if not records:
        return None
    first = records[0]
    if INVOICE_ID_FIELD in first:
        return INVOICE_ID_FIELD
    return None


def compute_total(items, price_key="price", qty_key="qty"):
    """Считает общую сумму как сумму price * qty по позициям."""
    total = 0.0
    for item in items:
        try:
            price = float(item.get(price_key, 0))
            qty = float(item.get(qty_key, 0))
            total += price * qty
        except (TypeError, ValueError):
            continue
    return round(total, 2)


def render_html(template_path, context):
    """Загружает HTML-шаблон через Jinja2 и подставляет context. Возвращает строку HTML."""
    env = Environment(
        loader=FileSystemLoader(str(template_path.parent)),
        autoescape=select_autoescape(("html",)),
    )
    template = env.get_template(template_path.name)
    return template.render(**context)


def html_to_pdf(html_string, output_path, font_config=None, extra_css=None):
    """
    Преобразует HTML-строку в PDF с помощью WeasyPrint.
    Поддерживает кириллицу через переданный font_config и CSS.
    """
    if font_config is None:
        font_config = FontConfiguration()
    html_doc = HTML(string=html_string)
    stylesheets = []
    if extra_css:
        stylesheets.append(CSS(string=extra_css, font_config=font_config))
    html_doc.write_pdf(output_path, stylesheets=stylesheets, font_config=font_config)


def open_pdf_in_system(pdf_path):
    """Открывает PDF в системной программе через webbrowser (file:// URL)."""
    path_obj = Path(pdf_path).resolve()
    file_url = path_obj.as_uri()
    webbrowser.open(file_url)


def main():
    ensure_directories()

    csv_files, json_files = scan_data_files()
    # Объединяем в один список с указанием типа
    data_files = [(p, "CSV") for p in csv_files] + [(p, "JSON") for p in json_files]
    templates = scan_templates()

    # --- Вывод списков (при запуске: доступные файлы с данными и шаблоны) ---
    print_separator("Доступные файлы с данными")
    if not data_files:
        print("  В папке ./data нет файлов .csv и .json. Добавьте данные и запустите снова.")
        sys.exit(1)
    for i, (path, kind) in enumerate(data_files, 1):
        print(f"  {i}. {path.name}  ({kind})")

    print_separator("Доступные шаблоны")
    if not templates:
        print("  В папке ./templates нет файлов .html. Добавьте шаблон и запустите снова.")
        sys.exit(1)
    for i, path in enumerate(templates, 1):
        print(f"  {i}. {path.name}")

    # --- Выбор файла данных ---
    print_separator()
    try:
        num_data = input("Введите номер файла данных: ").strip()
        idx_data = int(num_data)
        if idx_data < 1 or idx_data > len(data_files):
            print("Неверный номер файла данных.")
            sys.exit(1)
    except ValueError:
        print("Введите число.")
        sys.exit(1)

    # --- Выбор шаблона ---
    try:
        num_tpl = input("Введите номер шаблона: ").strip()
        idx_tpl = int(num_tpl)
        if idx_tpl < 1 or idx_tpl > len(templates):
            print("Неверный номер шаблона.")
            sys.exit(1)
    except ValueError:
        print("Введите число.")
        sys.exit(1)

    data_path, _ = data_files[idx_data - 1]
    template_path = templates[idx_tpl - 1]

    # --- Чтение данных ---
    try:
        records = read_data_file(data_path)
    except Exception as e:
        print(f"Ошибка чтения файла данных: {e}")
        sys.exit(1)

    if not records:
        print("В выбранном файле нет записей.")
        sys.exit(1)

    # --- Проверка поля invoice_id ---
    invoice_field = get_invoice_id_field_name(records)
    if invoice_field is None:
        print(f"Ошибка: в данных отсутствует обязательное поле '{INVOICE_ID_FIELD}'.")
        sys.exit(1)

    # --- Уникальные invoice_id ---
    invoice_ids = list({r[INVOICE_ID_FIELD] for r in records})
    invoice_ids.sort(key=lambda x: (str(x).lower(), x))

    print_separator("Доступные заказы (выберите для формирования счёта)")
    for i, inv_id in enumerate(invoice_ids, 1):
        print(f"  {i}. {inv_id}")

    # --- Выбор заказа для формирования счёта ---
    try:
        num_inv = input("Введите номер заказа (для формирования счёта): ").strip()
        idx_inv = int(num_inv)
        if idx_inv < 1 or idx_inv > len(invoice_ids):
            print("Неверный номер заказа.")
            sys.exit(1)
    except ValueError:
        print("Введите число.")
        sys.exit(1)

    chosen_invoice_id = invoice_ids[idx_inv - 1]
    items = [r for r in records if r[INVOICE_ID_FIELD] == chosen_invoice_id]
    total = compute_total(items)

    # --- Контекст для шаблона ---
    context = {
        "invoice_id": chosen_invoice_id,
        "items": items,
        "total": total,
        "date": datetime.now().strftime("%d.%m.%Y"),
        "payment_terms": PAYMENT_TERMS,
    }

    # --- Рендер HTML и генерация PDF ---
    try:
        html_content = render_html(template_path, context)
    except Exception as e:
        print(f"Ошибка рендеринга шаблона: {e}")
        sys.exit(1)

    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    safe_id = str(chosen_invoice_id).replace(os.sep, "_").replace(" ", "_")
    pdf_name = f"invoice_{safe_id}_{timestamp}.pdf"
    pdf_path = OUTPUT_DIR / pdf_name

    try:
        font_config = FontConfiguration()
        html_to_pdf(html_content, str(pdf_path), font_config=font_config, extra_css=CYRILLIC_CSS)
    except Exception as e:
        print(f"Ошибка генерации PDF: {e}")
        sys.exit(1)

    print_separator("Готово")
    print(f"  PDF сохранён: {pdf_path}")

    # --- Открытие в системной программе ---
    try:
        open_pdf_in_system(pdf_path)
        print("  PDF открыт в системной программе.")
    except Exception as e:
        print(f"  Не удалось открыть PDF автоматически: {e}")


if __name__ == "__main__":
    main()
