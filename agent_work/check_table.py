from pathlib import Path


def split_markdown_row(line: str):
    cleaned = line.strip()
    if not cleaned:
        return []
    if cleaned.startswith('|'):
        cleaned = cleaned[1:]
    if cleaned.endswith('|'):
        cleaned = cleaned[:-1]
    return [cell.strip() for cell in cleaned.split('|')]


def validate_table(path: Path):
    if not path.exists():
        raise FileNotFoundError(f"Missing table file: {path}")

    text = path.read_text(encoding='utf-8')
    lines = [line.rstrip() for line in text.splitlines()]
    table_lines = [line for line in lines if line.startswith('|')]

    if not table_lines:
        raise ValueError(f"No Markdown table found in {path}")

    header = split_markdown_row(table_lines[0])
    expected_cols = 12
    if len(header) != expected_cols:
        raise ValueError(
            f"Header column count mismatch: expected {expected_cols}, got {len(header)}\n"
            f"Header: {header}"
        )

    data_rows = []
    for i, row in enumerate(table_lines[1:], start=1):
        if row.startswith('| ---'):
            continue
        cells = split_markdown_row(row)
        if len(cells) != expected_cols:
            raise ValueError(
                f"Column mismatch at row {i}: expected {expected_cols}, got {len(cells)}\n"
                f"Row: {row}"
            )
        data_rows.append(cells)

    return {
        "header": header,
        "data_rows": data_rows,
        "table_rows": len(table_lines),
    }


def main():
    base_dir = Path(__file__).resolve().parent
    target = base_dir / 'temp_work.md'

    try:
        result = validate_table(target)
        print(f"file: {target.name}")
        print(f"header_cols: {len(result['header'])}")
        print(f"data_rows: {len(result['data_rows'])}")
        print("column_count_ok")
    except Exception as exc:
        print(f"ERROR: {exc}")
        raise SystemExit(1)


if __name__ == '__main__':
    main()
