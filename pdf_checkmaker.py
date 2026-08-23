#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Генератор PDF-счетов по данным из CSV/JSON и HTML-шаблонам.
Создаёт директории, сканирует файлы, позволяет выбрать данные и шаблон,
извлекает позиции заказа по invoice_id, подставляет в Jinja2-шаблон и генерирует PDF-счёт через WeasyPrint.
"""

import csv
import json
import math
import os
import re
import sys
import webbrowser
from datetime import datetime
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from pathlib import Path

# Проверка зависимостей при импорте
try:
    import pandas as pd
except ImportError:
    print("Ошибка: не установлена библиотека pandas. Выполните: pip install pandas")
    sys.exit(1)
try:
    from jinja2 import Environment, FileSystemLoader, select_autoescape, StrictUndefined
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
PRODUCT_NAME_FIELDS = ("product_name", "name", "product")
MONEY_QUANT = Decimal("0.01")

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

_WINDOWS_RESERVED = re.compile(r'[<>:"|?*\x00-\x1f]')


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


def _is_missing(value):
    """True для None, NaN и пустых строк."""
    if value is None:
        return True
    try:
        if pd.isna(value):
            return True
    except (TypeError, ValueError):
        pass
    if isinstance(value, str) and not value.strip():
        return True
    return False


def parse_decimal(value, field_name):
    """
    Преобразует значение в Decimal.
    Поддерживает целые, десятичные и строки с запятой как разделителем дробной части.
    """
    if _is_missing(value):
        raise ValueError(f"Отсутствует значение для поля '{field_name}'")

    if isinstance(value, bool):
        raise ValueError(f"Недопустимое значение для поля '{field_name}'")

    if isinstance(value, Decimal):
        if not value.is_finite():
            raise ValueError(f"Недопустимое число в поле '{field_name}'")
        return value

    if isinstance(value, float):
        if math.isnan(value) or math.isinf(value):
            raise ValueError(f"Недопустимое число в поле '{field_name}'")

    text = str(value).strip().replace("\u00a0", "").replace(" ", "")
    if not text:
        raise ValueError(f"Отсутствует значение для поля '{field_name}'")

    text = text.replace(",", ".")
    try:
        number = Decimal(text)
    except InvalidOperation as exc:
        raise ValueError(f"Недопустимое число в поле '{field_name}': {value!r}") from exc

    if not number.is_finite():
        raise ValueError(f"Недопустимое число в поле '{field_name}'")

    return number


def get_product_name(record):
    """Возвращает непустое название позиции или None."""
    for field in PRODUCT_NAME_FIELDS:
        value = record.get(field)
        if not _is_missing(value):
            return str(value).strip()
    return None


def normalize_invoice_id(value):
    """Нормализует invoice_id для сравнения и отображения."""
    if _is_missing(value):
        raise ValueError(f"Отсутствует обязательное поле '{INVOICE_ID_FIELD}'")
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    text = str(value).strip()
    if not text:
        raise ValueError(f"Пустое значение поля '{INVOICE_ID_FIELD}'")
    return text


def validate_records(records):
    """
    Проверяет все записи перед генерацией документа.
    Возвращает нормализованные записи с Decimal price и точным Decimal qty.

    Количество (qty) не является денежной величиной: его точность сохраняется
    как есть (не округляется до 2 знаков), чтобы малые значения вроде 0.004
    не превращались в 0. Нулевое количество допускается намеренно (например,
    для позиций-заглушек); строки с отрицательным qty отклоняются.
    """
    if not records:
        raise ValueError("В файле данных нет записей")

    # Сначала проверяем тип КАЖДОГО элемента, прежде чем обращаться к его полям —
    # иначе нечёткий TypeError мог возникнуть уже на первом элементе списка.
    for line_no, record in enumerate(records, start=1):
        if not isinstance(record, dict):
            raise ValueError(f"Строка {line_no}: ожидается объект (dict), получено {type(record).__name__}")

    if get_invoice_id_field_name(records) is None:
        raise ValueError(f"В данных отсутствует обязательное поле '{INVOICE_ID_FIELD}'")

    normalized = []
    for line_no, record in enumerate(records, start=1):
        invoice_id = normalize_invoice_id(record.get(INVOICE_ID_FIELD))
        product_name = get_product_name(record)
        if product_name is None:
            raise ValueError(
                f"Строка {line_no}: укажите название позиции "
                f"({', '.join(PRODUCT_NAME_FIELDS)})"
            )

        price = parse_decimal(record.get("price"), "price")
        qty = parse_decimal(record.get("qty"), "qty")
        if price < 0:
            raise ValueError(f"Строка {line_no}: цена не может быть отрицательной")
        if qty < 0:
            raise ValueError(f"Строка {line_no}: количество не может быть отрицательным")

        item = dict(record)
        item[INVOICE_ID_FIELD] = invoice_id
        item["product_name"] = product_name
        item["price"] = price.quantize(MONEY_QUANT, ROUND_HALF_UP)
        item["qty"] = qty
        normalized.append(item)

    return normalized


def unique_invoice_ids(records):
    """Возвращает отсортированный список уникальных invoice_id."""
    ids = {normalize_invoice_id(record[INVOICE_ID_FIELD]) for record in records}
    return sorted(ids, key=lambda value: (value.lower(), value))


def read_data_file(file_path):
    """
    Читает файл данных: CSV — с помощью pandas (альтернатива: стандартный модуль csv),
    JSON — стандартной библиотекой json.
    Возвращает список словарей. При ошибке выбрасывает исключение.
    """
    suffix = file_path.suffix.lower()
    if suffix == ".csv":
        try:
            # dtype=str: preserve leading zeros (e.g. "001") as text.
            # keep_default_na=False + na_filter=False: preserve literal NA/N/A/null
            # tokens in identifiers and product names; empty cells stay "".
            df = pd.read_csv(
                file_path,
                encoding="utf-8",
                dtype=str,
                keep_default_na=False,
                na_filter=False,
            )
            return df.to_dict(orient="records")
        except Exception:
            with open(file_path, "r", encoding="utf-8", newline="") as f:
                return list(csv.DictReader(f))
    if suffix == ".json":
        with open(file_path, "r", encoding="utf-8") as f:
            data = json.load(f, parse_float=Decimal)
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


def format_money(value):
    """
    Форматирует денежную величину как строку с ровно 2 знаками после запятой
    (без экспоненциальной записи). Единая точка форматирования денег для шаблонов.
    """
    if not isinstance(value, Decimal):
        value = parse_decimal(value, "amount")
    return format(value.quantize(MONEY_QUANT, ROUND_HALF_UP), "f")


def format_quantity(value):
    """
    Форматирует количество, сохраняя его исходную точность (не денежное округление)
    и без экспоненциальной записи/артефактов двоичной плавающей точки.
    """
    if not isinstance(value, Decimal):
        value = parse_decimal(value, "qty")
    return format(value, "f")


def line_total_decimal(price, qty):
    """
    Единая политика расчёта суммы по позиции: Decimal-умножение, затем
    округление ROUND_HALF_UP до 2 знаков. Это единственное место, где
    считается сумма строки — и товарные шаблоны, и итог документа
    обязаны использовать именно это значение, чтобы сумма отображаемых
    строк всегда совпадала с отображаемым итогом.
    """
    if not isinstance(price, Decimal):
        price = parse_decimal(price, "price")
    if not isinstance(qty, Decimal):
        qty = parse_decimal(qty, "qty")
    price = price.quantize(MONEY_QUANT, ROUND_HALF_UP)
    return (price * qty).quantize(MONEY_QUANT, ROUND_HALF_UP)


def compute_total(items, price_key="price", qty_key="qty"):
    """Сумма документа = сумма УЖЕ округлённых сумм по позициям (см. line_total_decimal)."""
    total = Decimal("0")
    for item in items:
        total += line_total_decimal(item.get(price_key), item.get(qty_key))
    return total.quantize(MONEY_QUANT, ROUND_HALF_UP)


def items_for_template(items):
    """
    Подготавливает позиции для Jinja2: только предвычисленные строки
    (название, цена, количество, сумма строки). Шаблоны не выполняют
    денежную арифметику — они лишь выводят готовые значения.
    """
    prepared = []
    for item in items:
        price = item["price"] if isinstance(item["price"], Decimal) else parse_decimal(item.get("price"), "price")
        qty = item["qty"] if isinstance(item["qty"], Decimal) else parse_decimal(item.get("qty"), "qty")
        total = line_total_decimal(price, qty)
        prepared.append({
            "product_name": item.get("product_name") or "—",
            "price": format_money(price),
            "qty": format_quantity(qty),
            "line_total": format_money(total),
        })
    return prepared


def resolve_template_path(template_path):
    """
    Проверяет, что шаблон находится внутри templates/ и существует.
    """
    path = Path(template_path).resolve()
    templates_root = TEMPLATES_DIR.resolve()
    if path.parent != templates_root or path.suffix.lower() != ".html":
        raise ValueError("Шаблон должен быть HTML-файлом из папки templates/")
    if not path.is_file():
        raise FileNotFoundError(f"Шаблон не найден: {path.name}")
    return path


def render_html(template_path, context):
    """Загружает HTML-шаблон через Jinja2 и подставляет context. Возвращает строку HTML."""
    template_path = resolve_template_path(template_path)
    env = Environment(
        loader=FileSystemLoader(str(template_path.parent)),
        autoescape=select_autoescape(("html", "htm")),
        undefined=StrictUndefined,
    )
    template = env.get_template(template_path.name)
    return template.render(**context)


def sanitize_invoice_id_for_filename(invoice_id, max_length=80):
    """Безопасное имя файла из invoice_id без path traversal и зарезервированных символов."""
    text = str(invoice_id).strip()
    text = text.replace("\\", "_").replace("/", "_")
    text = _WINDOWS_RESERVED.sub("_", text)
    text = text.strip(". ")
    if not text:
        text = "invoice"
    if len(text) > max_length:
        text = text[:max_length]
    return text


def _first_available_path(directory, base_name, suffix):
    """
    Возвращает первый свободный путь directory/base_name+suffix, добавляя
    _2, _3, ... при коллизии (существующий файл не перезаписывается).
    """
    candidate = (directory / f"{base_name}{suffix}").resolve()
    counter = 2
    while candidate.exists():
        candidate = (directory / f"{base_name}_{counter}{suffix}").resolve()
        counter += 1
    return candidate


def build_pdf_path(output_dir, invoice_id, timestamp=None):
    """
    Строит путь PDF внутри output_dir; не допускает выход за пределы каталога
    и не допускает молчаливой перезаписи уже существующего файла — при
    совпадении имени (одинаковый invoice_id/временная метка или коллизия
    после санитизации) добавляется читаемый суффикс _2, _3, ...
    """
    output_root = Path(output_dir).resolve()
    output_root.mkdir(parents=True, exist_ok=True)
    safe_id = sanitize_invoice_id_for_filename(invoice_id)
    ts = timestamp or datetime.now().strftime("%Y%m%d_%H%M%S")
    base_name = f"invoice_{safe_id}_{ts}"
    pdf_path = _first_available_path(output_root, base_name, ".pdf")
    try:
        pdf_path.relative_to(output_root)
    except ValueError as exc:
        raise ValueError("Недопустимое имя выходного файла") from exc
    return pdf_path


def html_to_pdf(html_string, output_path, font_config=None, extra_css=None):
    """
    Преобразует HTML-строку в PDF с помощью WeasyPrint.
    Поддерживает кириллицу через переданный font_config и CSS.
    При ошибке не оставляет частично записанный PDF.
    """
    if font_config is None:
        font_config = FontConfiguration()

    output_path = Path(output_path)
    temp_path = output_path.with_name(output_path.name + ".tmp")

    html_doc = HTML(string=html_string)
    stylesheets = []
    if extra_css:
        stylesheets.append(CSS(string=extra_css, font_config=font_config))

    try:
        html_doc.write_pdf(str(temp_path), stylesheets=stylesheets, font_config=font_config)
        temp_path.replace(output_path)
    except Exception:
        if temp_path.exists():
            temp_path.unlink()
        raise


def open_pdf_in_system(pdf_path):
    """
    Открывает PDF в системной программе через webbrowser (file:// URL).
    Возвращает True, если webbrowser сообщил об успешном открытии, иначе False.
    Успех/неуспех открытия не влияет на статус генерации PDF — файл уже сохранён.
    """
    path_obj = Path(pdf_path).resolve()
    if not path_obj.is_file():
        raise FileNotFoundError(f"PDF не найден: {path_obj}")
    file_url = path_obj.as_uri()
    return bool(webbrowser.open(file_url))


def main():
    ensure_directories()

    csv_files, json_files = scan_data_files()
    data_files = [(p, "CSV") for p in csv_files] + [(p, "JSON") for p in json_files]
    templates = scan_templates()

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

    try:
        num_tpl = input("Введите номер шаблона: ").strip()
        idx_tpl = int(num_tpl)
        if idx_tpl < 1 or idx_tpl > len(templates):
            print("Неверный номер шаблон.")
            sys.exit(1)
    except ValueError:
        print("Введите число.")
        sys.exit(1)

    data_path, _ = data_files[idx_data - 1]
    template_path = templates[idx_tpl - 1]

    try:
        records = read_data_file(data_path)
        records = validate_records(records)
    except Exception as e:
        print(f"Ошибка данных: {e}")
        sys.exit(1)

    invoice_ids = unique_invoice_ids(records)

    print_separator("Доступные заказы (выберите для формирования счёта)")
    for i, inv_id in enumerate(invoice_ids, 1):
        print(f"  {i}. {inv_id}")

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

    context = {
        "invoice_id": chosen_invoice_id,
        "items": items_for_template(items),
        "total": format_money(total),
        "date": datetime.now().strftime("%d.%m.%Y"),
        "payment_terms": PAYMENT_TERMS,
    }

    try:
        html_content = render_html(template_path, context)
    except Exception as e:
        print(f"Ошибка рендеринга шаблона: {e}")
        sys.exit(1)

    pdf_path = build_pdf_path(OUTPUT_DIR, chosen_invoice_id)

    try:
        font_config = FontConfiguration()
        html_to_pdf(html_content, pdf_path, font_config=font_config, extra_css=CYRILLIC_CSS)
    except Exception as e:
        print(f"Ошибка генерации PDF: {e}")
        sys.exit(1)

    if not pdf_path.is_file() or pdf_path.stat().st_size == 0:
        print("Ошибка генерации PDF: файл не создан.")
        sys.exit(1)

    print_separator("Готово")
    print(f"  PDF сохранён: {pdf_path}")

    try:
        opened = open_pdf_in_system(pdf_path)
        if opened:
            print("  PDF открыт в системной программе.")
        else:
            print("  Не удалось автоматически открыть PDF (файл сохранён, откройте вручную).")
    except Exception as e:
        print(f"  Не удалось открыть PDF автоматически: {e}")


if __name__ == "__main__":
    main()
