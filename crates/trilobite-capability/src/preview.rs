use std::io::Read;
use std::path::PathBuf;

use quick_xml::events::Event;
use quick_xml::Reader;
use serde::Serialize;

const MAX_PREVIEW_BYTES: usize = 10 * 1024 * 1024;

#[derive(Debug, Serialize)]
pub struct DocumentPreview {
    pub kind: String,
    pub title: String,
    pub markdown: String,
    pub plain_text: String,
}

/// 读取本地材料文件，供编辑器参考面板做只读文本/Markdown 预览。
/// 不依赖 Python sidecar，核心编辑功能离线可用。
pub fn preview_document(file_path: String) -> Result<DocumentPreview, String> {
    let path = PathBuf::from(&file_path);
    if !path.is_file() {
        return Err("文件不存在".to_string());
    }

    let bytes = std::fs::read(&path).map_err(|e| e.to_string())?;
    if bytes.is_empty() {
        return Err("空文件".to_string());
    }
    if bytes.len() > MAX_PREVIEW_BYTES {
        return Err("文件不能超过 10 MB".to_string());
    }

    let title = path
        .file_name()
        .and_then(|name| name.to_str())
        .unwrap_or("document")
        .to_string();

    let suffix = path
        .extension()
        .and_then(|ext| ext.to_str())
        .unwrap_or("")
        .to_ascii_lowercase();

    match suffix.as_str() {
        "pdf" => {
            let text = extract_pdf_text(&bytes)?;
            Ok(DocumentPreview {
                kind: "pdf".into(),
                title,
                markdown: text.clone(),
                plain_text: text,
            })
        }
        "docx" => {
            let markdown = extract_docx_markdown(&bytes)?;
            Ok(DocumentPreview {
                kind: "word".into(),
                title,
                plain_text: markdown.clone(),
                markdown,
            })
        }
        "txt" | "md" | "markdown" | "csv" | "json" | "log" => {
            let text = String::from_utf8_lossy(&bytes).into_owned();
            Ok(DocumentPreview {
                kind: "text".into(),
                title,
                markdown: text.clone(),
                plain_text: text,
            })
        }
        _ => Err(format!("不支持的文件类型：.{suffix}")),
    }
}

fn extract_pdf_text(bytes: &[u8]) -> Result<String, String> {
    pdf_extract::extract_text_from_mem(bytes).map_err(|e| format!("PDF 解析失败：{e}"))
}

fn extract_docx_markdown(bytes: &[u8]) -> Result<String, String> {
    let cursor = std::io::Cursor::new(bytes);
    let mut archive = zip::ZipArchive::new(cursor).map_err(|e| format!("Word 文档损坏：{e}"))?;
    let mut document_xml = archive
        .by_name("word/document.xml")
        .map_err(|_| "无效的 Word 文档".to_string())?;
    let mut xml = String::new();
    document_xml
        .read_to_string(&mut xml)
        .map_err(|e| format!("Word 文档读取失败：{e}"))?;
    Ok(parse_docx_xml_to_markdown(&xml))
}

fn parse_docx_xml_to_markdown(xml: &str) -> String {
    let mut reader = Reader::from_str(xml);
    reader.config_mut().trim_text(true);

    let mut parts: Vec<String> = Vec::new();
    let mut current_paragraph = String::new();
    let mut current_style = String::new();
    let mut in_table = false;
    let mut table_rows: Vec<Vec<String>> = Vec::new();
    let mut current_row: Vec<String> = Vec::new();
    let mut current_cell = String::new();
    let mut in_text = false;

    loop {
        match reader.read_event() {
            Ok(Event::Start(tag)) => {
                let local = String::from_utf8_lossy(tag.local_name().as_ref()).into_owned();
                match local.as_str() {
                    "p" => {
                        current_paragraph.clear();
                        current_style.clear();
                    }
                    "pStyle" => {
                        if let Some(value) = attr_value(&tag, "val") {
                            current_style = value;
                        }
                    }
                    "tbl" => {
                        in_table = true;
                        table_rows.clear();
                    }
                    "tr" => {
                        current_row.clear();
                    }
                    "tc" => {
                        current_cell.clear();
                    }
                    "t" => {
                        in_text = true;
                    }
                    _ => {}
                }
            }
            Ok(Event::Text(text)) => {
                if in_text {
                    let chunk = text.unescape().unwrap_or_default();
                    if in_table {
                        current_cell.push_str(&chunk);
                    } else {
                        current_paragraph.push_str(&chunk);
                    }
                }
            }
            Ok(Event::End(tag)) => {
                let local = String::from_utf8_lossy(tag.local_name().as_ref()).into_owned();
                match local.as_str() {
                    "t" => in_text = false,
                    "tc" => {
                        current_row.push(current_cell.trim().replace('\n', " "));
                        current_cell.clear();
                    }
                    "tr" => {
                        if !current_row.is_empty() {
                            table_rows.push(current_row.clone());
                        }
                        current_row.clear();
                    }
                    "tbl" => {
                        if !table_rows.is_empty() {
                            parts.push(render_docx_table(&table_rows));
                        }
                        table_rows.clear();
                        in_table = false;
                    }
                    "p" => {
                        let text = current_paragraph.trim();
                        if !text.is_empty() {
                            parts.push(format_paragraph(text, &current_style));
                        }
                        current_paragraph.clear();
                        current_style.clear();
                    }
                    _ => {}
                }
            }
            Ok(Event::Eof) => break,
            Err(_) => break,
            _ => {}
        }
    }

    parts.join("\n\n")
}

fn attr_value(tag: &quick_xml::events::BytesStart<'_>, key: &str) -> Option<String> {
    tag.attributes()
        .filter_map(|attr| attr.ok())
        .find(|attr| attr.key.as_ref() == key.as_bytes())
        .map(|attr| String::from_utf8_lossy(&attr.value).into_owned())
}

fn format_paragraph(text: &str, style: &str) -> String {
    let style_lower = style.to_ascii_lowercase();
    if style_lower.starts_with("heading") {
        let level_text = style_lower.trim_start_matches("heading").trim();
        let level = level_text.parse::<usize>().unwrap_or(2).clamp(1, 6);
        return format!("{} {text}", "#".repeat(level));
    }
    if style_lower.contains("list bullet") {
        return format!("- {text}");
    }
    if style_lower.contains("list number") {
        return format!("1. {text}");
    }
    text.to_string()
}

fn render_docx_table(rows: &[Vec<String>]) -> String {
    let column_count = rows.iter().map(|row| row.len()).max().unwrap_or(0);
    if column_count == 0 {
        return String::new();
    }

    let normalized: Vec<Vec<String>> = rows
        .iter()
        .map(|row| {
            let mut cells = row.clone();
            cells.resize(column_count, String::new());
            cells
        })
        .collect();

    let mut lines = Vec::new();
    lines.push(format!(
        "| {} |",
        normalized[0]
            .iter()
            .map(|cell| cell.as_str())
            .collect::<Vec<_>>()
            .join(" | ")
    ));
    lines.push(format!(
        "| {} |",
        (0..column_count)
            .map(|_| "---")
            .collect::<Vec<_>>()
            .join(" | ")
    ));
    for row in normalized.iter().skip(1) {
        lines.push(format!(
            "| {} |",
            row.iter().map(|cell| cell.as_str()).collect::<Vec<_>>().join(" | ")
        ));
    }
    lines.join("\n")
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn preview_rejects_missing_file() {
        assert!(preview_document("/tmp/inknote-missing-preview-file.pdf".into()).is_err());
    }

    #[test]
    fn format_heading_paragraph() {
        assert_eq!(format_paragraph("Title", "Heading1"), "# Title");
        assert_eq!(format_paragraph("Item", "List Bullet"), "- Item");
    }

    #[test]
    fn render_table_markdown() {
        let rows = vec![
            vec!["A".into(), "B".into()],
            vec!["1".into(), "2".into()],
        ];
        let table = render_docx_table(&rows);
        assert!(table.contains("| A | B |"));
        assert!(table.contains("| 1 | 2 |"));
    }
}
