# Отправка проекта в репозиторий

В репозиторий включаются только необходимые файлы (без venv, output и лишних данных).

## Что попадает в репозиторий

- `pdf_checkmaker.py` — основной скрипт (кроссплатформенный: Windows и macOS)
- `requirements.txt`
- `README.md`
- `.gitignore`
- `templates/` — все 5 шаблонов (invoice_classic, invoice_logo, invoice_modern, order_detailed, product_catalog)
- `data/invoices.csv` и `data/orders.json` — протестированные примеры данных

Не попадают: `venv/`, `output/`, `__pycache__/`, остальные файлы в `data/` (каталоги и т.п.).

## Команды для отправки (выполнить в папке проекта)

Убедитесь, что Git установлен и в терминале доступна команда `git`.

```bash
# 1. Инициализация (если ещё не сделано)
git init

# 2. Подключить удалённый репозиторий (подставьте URL своего репозитория)
git remote add origin <URL-вашего-репозитория>

# 3. Добавить только нужные файлы (шаблоны + протестированные данные)
git add .gitignore pdf_checkmaker.py requirements.txt README.md DEPLOY.md
git add templates/*.html
git add data/invoices.csv data/orders.json

# 4. Коммит
git commit -m "Initial commit: PDF Checkmaker with templates and sample data"

# 5. Ветка main и отправка (репозиторий пустой)
git branch -M main
git push -u origin main
```

Если репозиторий уже содержит коммиты (например, README от GitHub), сначала выполните:

```bash
git pull origin main --allow-unrelated-histories
```

затем снова `git add` и `git commit`, после чего `git push origin main`.

## Проверка после клонирования (Windows и macOS)

```bash
git clone <URL-вашего-репозитория>
cd pdf_checkmaker
python -m venv venv
# Windows: venv\Scripts\activate
# macOS: source venv/bin/activate
pip install -r requirements.txt
python pdf_checkmaker.py
```

Выберите файл данных (1 или 2), шаблон (1–5) и номер заказа — PDF должен сгенерироваться в `output/` и открыться.
