import html
import io
import re
from collections.abc import Generator

import docx
from docx.oxml.ns import qn
from docx.oxml.table import CT_Tbl
from docx.oxml.text.paragraph import CT_P
from docx.table import Table
from docx.text.paragraph import Paragraph, Run


def _sanitize_url(url: str) -> str:
    """Ensure url is safe to render in href."""
    clean = url.strip()
    if re.match(r"^(https?:\/\/|mailto:|tel:)", clean, re.IGNORECASE):
        return html.escape(clean)
    return "#"


def _render_run(run: Run) -> str:
    text = html.escape(run.text)
    if not text:
        return ""
    # Preserve line breaks within runs
    text = text.replace("\n", "<br/>")
    if run.bold:
        text = f"<strong>{text}</strong>"
    if run.italic:
        text = f"<em>{text}</em>"
    if run.underline:
        text = f"<u>{text}</u>"
    if getattr(run.font, "strike", False):
        text = f"<s>{text}</s>"
    return text


def _render_paragraph_contents(p: Paragraph) -> str:
    """Render paragraph runs and hyperlinks in order."""
    part = p.part
    out: list[str] = []
    for child in p._p:
        tag = child.tag.split("}")[-1]
        if tag == "r":
            run = Run(child, p)
            out.append(_render_run(run))
        elif tag == "hyperlink":
            r_id = child.get(qn("r:id"))
            target = ""
            if r_id and r_id in part.rels:
                target = part.rels[r_id].target_ref
            text_chunks = [
                c.text for c in child.iter() if c.tag.endswith("t") and c.text
            ]
            link_text = html.escape("".join(text_chunks))
            if target:
                safe_url = _sanitize_url(target)
                out.append(
                    f'<a href="{safe_url}" target="_blank" rel="noopener noreferrer" class="docx-link">{link_text}</a>'
                )
            else:
                out.append(link_text)
    return "".join(out)


def _iter_block_items(parent) -> Generator[Paragraph | Table, None, None]:
    for child in parent.element.body.iterchildren():
        if isinstance(child, CT_P):
            yield Paragraph(child, parent)
        elif isinstance(child, CT_Tbl):
            yield Table(child, parent)


def convert_docx_to_html(file_bytes: bytes) -> str:
    """Convert DOCX file bytes into formatted, clean, secure HTML."""
    try:
        doc = docx.Document(io.BytesIO(file_bytes))
    except Exception as e:
        raise ValueError(f"Failed to parse DOCX document: {e}") from e

    elements_html: list[str] = []
    in_list = False
    list_type = "ul"  # "ul" or "ol"

    def close_list():
        nonlocal in_list, list_type
        if in_list:
            elements_html.append(f"</{list_type}>")
            in_list = False

    for item in _iter_block_items(doc):
        if isinstance(item, Paragraph):
            style_name = (item.style.name if item.style else "").lower()
            inner = _render_paragraph_contents(item)

            # Check if this paragraph is a list item
            is_bullet = "bullet" in style_name
            is_number = "number" in style_name or "numbered" in style_name

            if is_bullet or is_number:
                current_type = "ol" if is_number else "ul"
                if in_list and list_type != current_type:
                    close_list()
                if not in_list:
                    in_list = True
                    list_type = current_type
                    elements_html.append(f'<{"ol" if is_number else "ul"} class="docx-list">')
                elements_html.append(f'<li class="docx-li">{inner or "&nbsp;"}</li>')
                continue

            # If not a list item, close any open list
            close_list()

            if not inner.strip():
                elements_html.append('<div class="docx-spacer"></div>')
                continue

            if "title" in style_name:
                elements_html.append(f'<h1 class="docx-title">{inner}</h1>')
            elif "subtitle" in style_name:
                elements_html.append(f'<p class="docx-subtitle">{inner}</p>')
            elif "heading 1" in style_name:
                elements_html.append(f'<h1 class="docx-h1">{inner}</h1>')
            elif "heading 2" in style_name:
                elements_html.append(f'<h2 class="docx-h2">{inner}</h2>')
            elif "heading 3" in style_name:
                elements_html.append(f'<h3 class="docx-h3">{inner}</h3>')
            elif "heading 4" in style_name or "heading 5" in style_name or "heading 6" in style_name:
                elements_html.append(f'<h4 class="docx-h4">{inner}</h4>')
            else:
                elements_html.append(f'<p class="docx-p">{inner}</p>')

        elif isinstance(item, Table):
            close_list()
            table_rows_html: list[str] = []
            for row_idx, row in enumerate(item.rows):
                cells_html: list[str] = []
                for cell in row.cells:
                    cell_inners = []
                    for cp in cell.paragraphs:
                        cin = _render_paragraph_contents(cp)
                        if cin.strip():
                            cell_inners.append(f'<p class="docx-cell-p">{cin}</p>')
                    cell_content = "".join(cell_inners) or "&nbsp;"
                    tag = "th" if row_idx == 0 and len(item.rows) > 1 else "td"
                    cells_html.append(f'<{tag} class="docx-{tag}">{cell_content}</{tag}>')
                table_rows_html.append(f'<tr>{"".join(cells_html)}</tr>')

            tbody = "".join(table_rows_html)
            elements_html.append(
                f'<div class="docx-table-container"><table class="docx-table"><tbody>{tbody}</tbody></table></div>'
            )

    close_list()

    body_html = "\n".join(elements_html)
    return f"""<div class="docx-rendered-document">
{body_html}
</div>"""
