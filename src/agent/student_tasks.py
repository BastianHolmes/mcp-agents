"""
student_tasks.py

В этом файле студенты реализуют интеграцию с облачной LLM,
запуск pytest и формирование отчёта.

Все функции вызываются из orchestrator.py.
"""

import asyncio
import os
import platform
import re
import subprocess
import sys
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, Tuple

from dotenv import load_dotenv
from openai import OpenAI

# Загружаем .env из корня проекта
load_dotenv(Path(__file__).resolve().parents[2] / ".env")


# ============================================================
# 1️⃣ Генерация тестов через облачную LLM
# ============================================================

async def generate_tests_with_llm(
    user_goal: str,
    features: Dict[str, Any],
    rag_chunks: Any,
    merged_source: str,
) -> str:
    """
    Обращается к KIMI (Moonshot AI) через OpenAI-совместимый API,
    передаёт merged-код, RAG-чанки и features,
    возвращает строку с Python-кодом pytest-тестов.
    """
    client = OpenAI(
        api_key=os.environ["MOONSHOT_API_KEY"],
        base_url="https://api.moonshot.ai/v1",
    )

    # Формируем контекст из RAG-чанков
    if isinstance(rag_chunks, list):
        rag_text = "\n\n".join(
            chunk.get("text", str(chunk)) if isinstance(chunk, dict) else str(chunk)
            for chunk in rag_chunks
        )
    else:
        rag_text = str(rag_chunks)

    prompt = f"""You are a Python test engineer. Generate pytest tests for the OrderValidator class.

## User Goal
{user_goal}

## Merged Source Code (the code under test)
```python
{merged_source}
```

## Detected Features
{features}

## Testing Rules and Documentation (from RAG)
{rag_text}

## CRITICAL: Read the source code carefully. Here is the exact behavior:
- `order_id`: required, non-empty string, **minimum 6 characters** (len >= 6). Use "ORD-001" or "123456" for valid orders.
- `items`: required, non-empty. Can be list[dict] or dict[sku->qty] (both normalized).
- Each item: `sku` (non-empty string), `qty` (int > 0).
- `currency`: optional. If present, must be 3-letter alphabetic string. **Valid currencies like "usd" are accepted and normalized to uppercase "USD"** — they do NOT produce errors. Only non-3-letter or non-alpha strings (e.g., "US", "123", "ABCD") produce errors.
- `customer_email`: optional. Validated with regex `^[^@\\s]+@[^@\\s]+\\.[^@\\s]+$`. "user@example.com" is valid. "not_an_email" is invalid.
- Errors are returned **sorted by (field, code, message)** for stable comparison.
- When testing a specific field error, make sure ALL other fields are valid so you only get the expected error.

## Requirements
1. Use `pytest` and `pytest.mark.parametrize` where appropriate.
2. Import as: `from build.order_validator import OrderValidator, ValidationError`
3. Cover: happy path, order_id errors, items errors, item field errors, currency, email, type errors, edge cases.
4. **Each test case must have ALL required fields valid except the one being tested.**
5. Return ONLY valid Python code. No markdown fences, no explanations.
"""

    response = await asyncio.to_thread(
        client.chat.completions.create,
        model="moonshot-v1-auto",
        messages=[
            {"role": "system", "content": "You are a Python test engineer. Output ONLY valid Python code, no markdown."},
            {"role": "user", "content": prompt},
        ],
    )

    code = response.choices[0].message.content.strip()

    # Удаляем markdown-обёртки если LLM их добавил
    code = re.sub(r"^```python\s*\n?", "", code)
    code = re.sub(r"\n?```\s*$", "", code)

    return code


# ============================================================
# 2️⃣ Preflight: проверка, что тесты запускаются
# ============================================================

async def preflight_tests(project_root: Path) -> Dict[str, Any]:
    """
    Запускает pytest --collect-only для проверки,
    что тесты собираются без синтаксических ошибок.
    """
    result = await asyncio.to_thread(
        subprocess.run,
        [sys.executable, "-m", "pytest", "--collect-only", "-q",
         str(project_root / "tests" / "test_order_validator.py")],
        capture_output=True,
        text=True,
        cwd=str(project_root),
        env={**os.environ, "PYTHONPATH": str(project_root)},
    )

    output = (result.stdout + "\n" + result.stderr).strip()
    return {
        "exit_code": result.returncode,
        "output": output,
    }


# ============================================================
# 3️⃣ Запуск тестов
# ============================================================

async def run_tests(project_root: Path) -> Dict[str, Any]:
    """
    Запускает pytest -v и возвращает exit_code + output.
    """
    result = await asyncio.to_thread(
        subprocess.run,
        [sys.executable, "-m", "pytest", "-v",
         str(project_root / "tests" / "test_order_validator.py")],
        capture_output=True,
        text=True,
        cwd=str(project_root),
        env={**os.environ, "PYTHONPATH": str(project_root)},
    )

    output = (result.stdout + "\n" + result.stderr).strip()
    return {
        "exit_code": result.returncode,
        "output": output[:20000],
    }


# ============================================================
# 4️⃣ Разбор результата pytest
# ============================================================

def summarize_pytest_result(exit_code: int, output: str) -> Tuple[str, str]:
    """
    По exit_code определяет статус (PASS/FAIL),
    извлекает ключевые ошибки и traceback из output.
    """
    status = "PASS" if exit_code == 0 else "FAIL"

    if status == "PASS":
        # Извлекаем summary line
        match = re.search(r"(\d+ passed.*)", output)
        findings = match.group(1) if match else "All tests passed."
    else:
        findings_parts = []

        # Извлекаем FAILED строки
        failed_lines = re.findall(r"FAILED (.+)", output)
        if failed_lines:
            findings_parts.append("Failed tests:\n" + "\n".join(f"  - {l}" for l in failed_lines))

        # Извлекаем short test summary
        summary_match = re.search(r"=+ short test summary info =+\n(.*?)(?:\n=|\Z)", output, re.DOTALL)
        if summary_match:
            findings_parts.append("Summary:\n" + summary_match.group(1).strip())

        # Извлекаем summary line (e.g. "3 failed, 5 passed")
        result_match = re.search(r"=+ (\d+ failed.*?) =+", output)
        if result_match:
            findings_parts.append(f"Result: {result_match.group(1)}")

        # Извлекаем ошибки/tracebacks (первые 5)
        errors = re.findall(r"((?:E\s+.+\n?)+)", output)
        if errors:
            unique_errors = list(dict.fromkeys(e.strip() for e in errors[:5]))
            findings_parts.append("Errors:\n" + "\n".join(f"  {e}" for e in unique_errors))

        findings = "\n\n".join(findings_parts) if findings_parts else f"Tests failed with exit code {exit_code}."

    return status, findings


# ============================================================
# 5️⃣ Что именно тестировалось
# ============================================================

def build_what_was_tested(features: Dict[str, Any], rag_chunks: Any) -> str:
    """
    На основе features и RAG-чанков формирует описание
    покрытия тестами.
    """
    sections = [
        "### Tested scenarios",
        "",
        "**Core validation:**",
        "- Happy path: valid order returns no errors",
        "- `order_id`: required, non-empty string, minimum 6 characters",
        "- `items`: required, non-empty list of dicts with `sku` (non-empty string) and `qty` (int > 0)",
        "- Type errors: non-dict order, non-dict items in list",
    ]

    if features.get("currency"):
        sections.extend([
            "",
            "**Currency validation:**",
            "- Must be 3-letter alphabetic string",
            "- Normalized to uppercase",
            "- Invalid formats rejected",
        ])

    if features.get("email"):
        sections.extend([
            "",
            "**Email validation:**",
            "- Must match regex `^[^@\\s]+@[^@\\s]+\\.[^@\\s]+$`",
            "- Invalid emails rejected",
        ])

    if features.get("total"):
        sections.extend([
            "",
            "**Total/price validation:**",
            "- If `total` and item `price` present, total must equal sum(price * qty)",
        ])

    sections.extend([
        "",
        "**Edge cases:**",
        "- Empty items list",
        "- `qty=0` or negative",
        "- Empty string `sku`",
        "- Short `order_id` (< 6 chars)",
    ])

    # Добавляем информацию о RAG-контексте
    if isinstance(rag_chunks, list) and rag_chunks:
        sections.extend([
            "",
            f"**RAG context:** {len(rag_chunks)} document chunks used to inform test generation.",
        ])

    return "\n".join(sections)


# ============================================================
# 6️⃣ Финальный отчёт
# ============================================================

def render_test_report(
    user_goal: str,
    status: str,
    findings: str,
    pytest_output: str,
    what_was_tested: str,
    template_path: Path,
) -> str:
    """
    Читает шаблон отчёта, подставляет значения и возвращает markdown.
    """
    template = template_path.read_text(encoding="utf-8")

    # Определяем next_steps
    if status == "PASS":
        next_steps = (
            "- All tests pass. Consider adding more edge-case tests.\n"
            "- Review merged code for production readiness.\n"
            "- Integrate into CI/CD pipeline."
        )
    else:
        next_steps = (
            "- Fix failing tests or adjust merged code to match expected behavior.\n"
            "- Re-run the pipeline after fixes.\n"
            "- Review RAG documentation for missed requirements."
        )

    # Получаем версию pytest
    try:
        import pytest
        pytest_version = pytest.__version__
    except ImportError:
        pytest_version = "unknown"

    replacements = {
        "{{date}}": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "{{status}}": status,
        "{{python}}": sys.version.split()[0],
        "{{pytest}}": pytest_version,
        "{{os}}": f"{platform.system()} {platform.release()}",
        "{{what_was_tested}}": what_was_tested,
        "{{pytest_output}}": pytest_output[:2000],
        "{{findings}}": findings,
        "{{next_steps}}": next_steps,
    }

    report = template
    for placeholder, value in replacements.items():
        report = report.replace(placeholder, value)

    return report
