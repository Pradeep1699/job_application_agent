import re
from pathlib import Path
from fpdf import FPDF


def _safe_slug(text: str) -> str:
    return re.sub(r"[^a-zA-Z0-9_-]+", "_", text).strip("_")[:40] or "company"


def _clean_latin1(text: str) -> str:
    replacements = {
        "\u2013": "-",
        "\u2014": "-",
        "\u2018": "'",
        "\u2019": "'",
        "\u201c": '"',
        "\u201d": '"',
        "\u2022": "-",
        "\u00a0": " ",
    }
    for src, dst in replacements.items():
        text = text.replace(src, dst)
    return text.encode("latin-1", "replace").decode("latin-1")


def _wrap_long_tokens(text: str, max_len: int = 65) -> str:
    parts: list[str] = []
    for token in text.split(" "):
        if len(token) > max_len:
            chunks = [token[i : i + max_len] for i in range(0, len(token), max_len)]
            parts.append(" ".join(chunks))
        else:
            parts.append(token)
    return " ".join(parts)


def _write_line(pdf: FPDF, text: str, font_size: float, style: str = "", line_h: float = 5.0) -> None:
    usable_width = pdf.w - pdf.l_margin - pdf.r_margin
    if usable_width <= 10:
        usable_width = 180.0
    pdf.set_x(pdf.l_margin)
    pdf.set_font("Helvetica", style, font_size)
    safe_text = _wrap_long_tokens(text)
    pdf.multi_cell(usable_width, line_h, safe_text)


def build_tailored_pdf(job_id: str, company: str, tailored_md: str) -> str:
    folder = Path("output") / f"{_safe_slug(job_id)}_{_safe_slug(company)}"
    folder.mkdir(parents=True, exist_ok=True)
    pdf_path = folder / "tailored_resume.pdf"

    pdf = FPDF()
    pdf.set_margins(15, 14, 15)
    pdf.set_auto_page_break(auto=True, margin=14)
    pdf.add_page()

    for raw_line in tailored_md.splitlines():
        line = _clean_latin1(raw_line.strip())
        if not line or set(line) <= {"-", "=", "*", "#"}:
            pdf.ln(2.5)
            continue

        if line.startswith("# "):
            _write_line(pdf, line[2:].strip().replace("**", ""), 14, "B", 6.5)
            pdf.ln(1)
        elif line.startswith("## "):
            pdf.ln(2)
            heading = line[3:].strip().replace("**", "").upper()
            _write_line(pdf, heading, 10.5, "B", 5.5)
            y = pdf.get_y()
            pdf.line(pdf.l_margin, y, pdf.w - pdf.r_margin, y)
            pdf.ln(2)
        elif line.startswith("### "):
            _write_line(pdf, line[4:].strip().replace("**", ""), 10, "B", 5.2)
        elif line.startswith(("- ", "* ")):
            bullet_text = line[2:].strip().replace("**", "")
            _write_line(pdf, f"- {bullet_text}", 9.5, "", 4.8)
        else:
            clean_line = line.replace("**", "")
            _write_line(pdf, clean_line, 9.5, "", 4.8)

    pdf.output(str(pdf_path))
    return str(pdf_path)
