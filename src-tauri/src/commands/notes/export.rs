use std::io::{Cursor, Write as _};
use std::path::{Path, PathBuf};

use base64::Engine as _;
use image::GenericImageView as _;
use tauri::State;

use crate::state::AppState;

// ── Markdown 渲染 ────────────────────────────────────────────────────────────

fn render_md_export(note: &trilobite_legacy::Note) -> String {
    let mut fm = note.front_matter.clone();
    fm.blocknote_content = None;
    fm.trash_original_id = None;
    fm.deleted_at_trash = None;
    fm.encrypted = false;
    fm.encrypted_nonce = None;
    fm.encrypted_salt = None;
    let yaml = serde_yaml::to_string(&fm).unwrap_or_default();
    format!("---\n{}---\n\n{}", yaml, note.body)
}

// ── HTML 渲染（单篇 + 合并文集） ─────────────────────────────────────────────

fn comrak_options() -> comrak::Options<'static> {
    let mut options = comrak::Options::default();
    options.extension.table = true;
    options.extension.strikethrough = true;
    options.extension.tasklist = true;
    options.extension.autolink = true;
    options.extension.math_dollars = true;
    options.render.unsafe_ = true;
    options
}

fn render_html_body(note: &trilobite_legacy::Note, preprocessed_body: Option<&str>) -> String {
    let preprocessed = match preprocessed_body {
        Some(body) => body.to_string(),
        None => note.body.replace(
            "<!-- excalidraw (visual content in blocknote_content) -->",
            "<div class=\"excalidraw-ph\">[ Excalidraw 图表 — 请在 InkNote 中查看 ]</div>",
        ),
    };
    comrak::markdown_to_html(&preprocessed, &comrak_options())
}

fn render_html_export(note: &trilobite_legacy::Note, preprocessed_body: Option<&str>) -> String {
    let html_body = render_html_body(note, preprocessed_body);
    let title = html_escape(&note.front_matter.title);
    html_page_template(&title, &html_body, true)
}

fn render_print_html_export(note: &trilobite_legacy::Note, preprocessed_body: Option<&str>) -> String {
    let html_body = render_html_body(note, preprocessed_body);
    let title = html_escape(&note.front_matter.title);
    let print_button = r#"<div class="no-print print-actions">
<button onclick="window.print()">打印 / 保存为 PDF</button>
</div>"#;
    let print_css = r#"<style>
.print-actions{position:sticky;top:0;z-index:10;text-align:center;margin:-16px -24px 24px;padding:12px;background:rgba(255,255,255,0.92);backdrop-filter:blur(10px);border-bottom:1px solid #eaecef}
.print-actions button{padding:10px 24px;background:#0366d6;color:#fff;border:none;border-radius:6px;font-size:14px;cursor:pointer}
.print-actions button:hover{background:#0256b8}
@page{size:A4;margin:0}
@media print{.no-print{display:none!important}body{margin:0;padding:15mm 20mm;max-width:none}}
</style>"#;
    html_page_template_inner(&title, &format!("{print_button}{html_body}"), true, false)
        .replace("</head>", &format!("{print_css}</head>"))
}

fn html_page_template_inner(title: &str, body: &str, with_scripts: bool, show_h1: bool) -> String {
    let scripts = if with_scripts {
        r#"<script src="https://cdn.jsdelivr.net/npm/mermaid@11/dist/mermaid.min.js" crossorigin="anonymous"></script>
<script src="https://cdn.jsdelivr.net/npm/katex@0.16.11/dist/katex.min.js" crossorigin="anonymous"></script>
<script>
document.addEventListener('DOMContentLoaded', function() {
  document.querySelectorAll('pre > code.language-mermaid').forEach(function(code) {
    var div = document.createElement('div');
    div.className = 'mermaid';
    div.textContent = code.textContent;
    code.parentNode.replaceWith(div);
  });
  mermaid.initialize({ startOnLoad: true, securityLevel: 'loose' });

  document.querySelectorAll('pre > code.language-d2').forEach(function(code) {
    var badge = document.createElement('div');
    badge.className = 'd2-badge';
    badge.textContent = 'D2 Diagram';
    code.parentNode.insertBefore(badge, code.parentNode.firstChild);
  });

  document.querySelectorAll('span[data-math-style]').forEach(function(el) {
    var display = el.getAttribute('data-math-style') === 'display';
    try { katex.render(el.textContent, el, { displayMode: display, throwOnError: false }); }
    catch(e) {}
  });
});
</script>"#
    } else {
        ""
    };

    format!(
        r#"<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{title}</title>
<link rel="stylesheet" href="https://cdn.jsdelivr.net/npm/katex@0.16.11/dist/katex.min.css" crossorigin="anonymous">
<style>
body{{font-family:-apple-system,BlinkMacSystemFont,'Segoe UI',Roboto,sans-serif;max-width:800px;margin:40px auto;padding:0 24px;line-height:1.7;color:#24292e;}}
h1,h2,h3,h4{{margin-top:1.5em;border-bottom:1px solid #eaecef;padding-bottom:0.3em;}}
pre{{background:#f6f8fa;padding:16px;border-radius:6px;overflow-x:auto;margin:1em 0;}}
code{{background:#f6f8fa;padding:2px 6px;border-radius:3px;font-size:0.875em;}}
pre code{{background:none;padding:0;font-size:1em;}}
blockquote{{border-left:4px solid #dfe2e5;margin:0;padding:0 16px;color:#6a737d;}}
table{{border-collapse:collapse;width:100%;margin:1em 0;}}
td,th{{border:1px solid #dfe2e5;padding:8px 12px;text-align:left;}}
th{{background:#f6f8fa;font-weight:600;}}
tr:nth-child(even){{background:#fafbfc;}}
img{{max-width:100%;height:auto;}}
a{{color:#0366d6;text-decoration:none;}}
a:hover{{text-decoration:underline;}}
hr{{border:none;border-top:1px solid #eaecef;margin:24px 0;}}
input[type=checkbox]{{margin-right:6px;}}
.mermaid{{text-align:center;margin:1.5em 0;}}
.d2-badge{{font-size:11px;font-weight:600;color:#5468ff;margin-bottom:4px;}}
span[data-math-style="display"]{{display:block;text-align:center;margin:1.2em 0;overflow-x:auto;padding:4px 0;}}
.excalidraw-ph{{border:1px dashed #ccc;padding:16px;border-radius:8px;color:#999;text-align:center;margin:1em 0;font-style:italic;}}
</style>
</head>
<body>
{h1}{body}
{scripts}
</body>
</html>"#,
        h1 = if show_h1 {
            format!("<h1>{title}</h1>\n")
        } else {
            String::new()
        },
    )
}

fn html_page_template(title: &str, body: &str, with_scripts: bool) -> String {
    html_page_template_inner(title, body, with_scripts, true)
}

// ── DOCX 渲染 ────────────────────────────────────────────────────────────────

fn extract_text_from_node<'a>(node: &'a comrak::nodes::AstNode<'a>) -> String {
    let mut buf = String::new();
    for n in node.children() {
        match &n.data.borrow().value {
            comrak::nodes::NodeValue::Text(t) => buf.push_str(t),
            comrak::nodes::NodeValue::Code(c) => buf.push_str(&c.literal),
            comrak::nodes::NodeValue::SoftBreak | comrak::nodes::NodeValue::LineBreak => {
                buf.push(' ');
            }
            _ => buf.push_str(&extract_text_from_node(n)),
        }
    }
    buf
}

fn collect_runs_from_node<'a>(
    node: &'a comrak::nodes::AstNode<'a>,
    bold: bool,
    italic: bool,
    image_context: &DocxImageContext<'_>,
) -> Vec<docx_rs::Run> {
    let mut runs = Vec::new();
    for child in node.children() {
        match &child.data.borrow().value {
            comrak::nodes::NodeValue::Text(t) => {
                let mut run = docx_rs::Run::new().add_text(t.clone());
                if bold {
                    run = run.bold();
                }
                if italic {
                    run = run.italic();
                }
                runs.push(run);
            }
            comrak::nodes::NodeValue::Strong => {
                runs.extend(collect_runs_from_node(child, true, italic, image_context));
            }
            comrak::nodes::NodeValue::Emph => {
                runs.extend(collect_runs_from_node(child, bold, true, image_context));
            }
            comrak::nodes::NodeValue::Code(c) => {
                runs.push(docx_rs::Run::new().add_text(c.literal.clone()));
            }
            comrak::nodes::NodeValue::SoftBreak | comrak::nodes::NodeValue::LineBreak => {
                runs.push(docx_rs::Run::new().add_text(" "));
            }
            comrak::nodes::NodeValue::Link(_) => {
                runs.extend(collect_runs_from_node(child, bold, italic, image_context));
            }
            comrak::nodes::NodeValue::Image(link) => {
                if let Some(run) = docx_image_run(&link.url, image_context) {
                    runs.push(run);
                } else {
                    let alt = extract_text_from_node(child);
                    if !alt.is_empty() {
                        runs.push(docx_rs::Run::new().add_text(format!("[图片: {alt}]")));
                    }
                }
            }
            comrak::nodes::NodeValue::HtmlInline(html) => {
                for src in extract_html_image_sources(html) {
                    if let Some(run) = docx_image_run(&src, image_context) {
                        runs.push(run);
                    }
                }
            }
            _ => {}
        }
    }
    runs
}

struct DocxImageContext<'a> {
    note_dir: &'a Path,
    vault_root: &'a Path,
    project_data: &'a Path,
}

fn resolve_export_asset(
    src: &str,
    note_dir: &Path,
    vault_root: &Path,
    project_data: &Path,
) -> PathBuf {
    let cleaned = decode_percent_path(src.split(['?', '#']).next().unwrap_or(src));
    let relative = cleaned.strip_prefix("file://").unwrap_or(&cleaned);
    let normalized = relative.replace('\\', "/");
    let stripped = normalized.strip_prefix("./").unwrap_or(&normalized);
    if let Some(idx) = stripped.find(".inknote/") {
        return crate::data_dir::resolve_logical_inknote(
            vault_root,
            project_data,
            &stripped[idx..],
        );
    }
    let path = Path::new(stripped);
    if path.is_absolute() {
        path.to_path_buf()
    } else {
        note_dir.join(path)
    }
}

fn is_allowed_export_path(canonical: &Path, vault_root: &Path, project_data: &Path) -> bool {
    let vault = vault_root
        .canonicalize()
        .unwrap_or_else(|_| vault_root.to_path_buf());
    let project = project_data
        .canonicalize()
        .unwrap_or_else(|_| project_data.to_path_buf());
    canonical.starts_with(&vault) || canonical.starts_with(&project)
}

fn decode_percent_path(value: &str) -> String {
    let bytes = value.as_bytes();
    let mut decoded = Vec::with_capacity(bytes.len());
    let mut index = 0;
    while index < bytes.len() {
        if bytes[index] == b'%' && index + 2 < bytes.len() {
            if let (Some(high), Some(low)) = (
                (bytes[index + 1] as char).to_digit(16),
                (bytes[index + 2] as char).to_digit(16),
            ) {
                decoded.push(((high << 4) | low) as u8);
                index += 3;
                continue;
            }
        }
        decoded.push(bytes[index]);
        index += 1;
    }
    String::from_utf8(decoded).unwrap_or_else(|_| value.to_string())
}

fn load_docx_image(src: &str, context: &DocxImageContext<'_>) -> Result<Vec<u8>, String> {
    if let Some(data) = src.strip_prefix("data:image/") {
        let (metadata, payload) = data
            .split_once(',')
            .ok_or_else(|| "无效的图片 data URI".to_string())?;
        if metadata.starts_with("svg+") {
            return Err("DOCX 不支持直接嵌入 SVG，请先栅格化".to_string());
        }
        if !metadata.contains(";base64") {
            return Err("图片 data URI 必须使用 base64".to_string());
        }
        return base64::engine::general_purpose::STANDARD
            .decode(payload)
            .map_err(|e| format!("图片 base64 解码失败: {e}"));
    }
    if src.starts_with("http://") || src.starts_with("https://") {
        return Err("远程图片未下载到本地".to_string());
    }

    let clean = decode_percent_path(src.split(['?', '#']).next().unwrap_or(src));
    let relative = clean.strip_prefix("file://").unwrap_or(&clean);
    let candidate = resolve_export_asset(
        relative,
        context.note_dir,
        context.vault_root,
        context.project_data,
    );
    let canonical = candidate
        .canonicalize()
        .map_err(|e| format!("读取图片 {} 失败: {e}", candidate.display()))?;
    if !is_allowed_export_path(&canonical, context.vault_root, context.project_data) {
        return Err("图片路径超出当前 Vault".to_string());
    }
    std::fs::read(&canonical).map_err(|e| format!("读取图片 {} 失败: {e}", canonical.display()))
}

fn docx_image_run(src: &str, context: &DocxImageContext<'_>) -> Option<docx_rs::Run> {
    let bytes = load_docx_image(src, context).ok()?;
    let decoded = image::load_from_memory(&bytes).ok()?;
    let (width, height) = decoded.dimensions();
    if width == 0 || height == 0 {
        return None;
    }
    let scale = (600.0 / width as f64).min(800.0 / height as f64).min(1.0);
    let display_width = (width as f64 * scale).round().max(1.0) as u32;
    let display_height = (height as f64 * scale).round().max(1.0) as u32;
    let pic = docx_rs::Pic::new(&bytes).size(display_width * 9525, display_height * 9525);
    Some(docx_rs::Run::new().add_image(pic))
}

fn extract_html_image_sources(html: &str) -> Vec<String> {
    let mut sources = Vec::new();
    let mut remaining = html;
    while let Some(image_start) = remaining.find("<img") {
        remaining = &remaining[image_start + 4..];
        let Some(tag_end) = remaining.find('>') else {
            break;
        };
        let tag = &remaining[..tag_end];
        if let Some(src_start) = tag.find("src=") {
            let value = tag[src_start + 4..].trim_start();
            if let Some(quote) = value.chars().next().filter(|c| *c == '\"' || *c == '\'') {
                let quoted = &value[quote.len_utf8()..];
                if let Some(end) = quoted.find(quote) {
                    sources.push(quoted[..end].to_string());
                }
            }
        }
        remaining = &remaining[tag_end + 1..];
    }
    sources
}

fn build_docx_bytes(
    note: &trilobite_legacy::Note,
    body: &str,
    note_dir: &Path,
    vault_root: &Path,
    project_data: &Path,
) -> Result<Vec<u8>, String> {
    use comrak::nodes::{ListType, NodeValue};
    use comrak::{parse_document, Arena};
    use docx_rs::{Docx, Paragraph, Run};

    let arena = Arena::new();
    // 必须用 comrak_options() 而非 default()，否则 GFM 表格扩展未启用，
    // 表格会退化为普通段落文字。
    let root = parse_document(&arena, body, &comrak_options());
    let image_context = DocxImageContext {
        note_dir,
        vault_root,
        project_data,
    };

    let mut docx = Docx::new();

    // 笔记标题
    let title_text = note.front_matter.title.clone();
    docx = docx
        .add_paragraph(Paragraph::new().add_run(Run::new().add_text(title_text).bold().size(52)));
    docx = docx.add_paragraph(Paragraph::new());

    for node in root.children() {
        match &node.data.borrow().value {
            NodeValue::Heading(h) => {
                let level = h.level;
                let (size, style) = match level {
                    1 => (48usize, "Heading1"),
                    2 => (36usize, "Heading2"),
                    3 => (28usize, "Heading3"),
                    _ => (24usize, "Heading4"),
                };
                let text = extract_text_from_node(node);
                docx = docx.add_paragraph(
                    Paragraph::new()
                        .style(style)
                        .add_run(Run::new().add_text(text).bold().size(size)),
                );
            }
            NodeValue::Paragraph => {
                let mut para = Paragraph::new();
                for run in collect_runs_from_node(node, false, false, &image_context) {
                    para = para.add_run(run);
                }
                docx = docx.add_paragraph(para);
            }
            NodeValue::List(list_info) => {
                let is_ordered = matches!(list_info.list_type, ListType::Ordered);
                let mut item_num = list_info.start;
                for item in node.children() {
                    for item_content in item.children() {
                        let is_para =
                            matches!(&item_content.data.borrow().value, NodeValue::Paragraph);
                        if is_para {
                            let prefix = if is_ordered {
                                let n = item_num;
                                item_num += 1;
                                format!("{n}. ")
                            } else {
                                "• ".to_string()
                            };
                            let mut para = Paragraph::new().add_run(Run::new().add_text(prefix));
                            for run in
                                collect_runs_from_node(item_content, false, false, &image_context)
                            {
                                para = para.add_run(run);
                            }
                            docx = docx.add_paragraph(para);
                        }
                    }
                }
            }
            NodeValue::CodeBlock(cb) => {
                let code = cb.literal.clone();
                for line in code.lines() {
                    docx = docx.add_paragraph(
                        Paragraph::new().add_run(Run::new().add_text(line.to_string()).size(20)),
                    );
                }
            }
            NodeValue::BlockQuote => {
                let text = extract_text_from_node(node);
                docx = docx.add_paragraph(
                    Paragraph::new().add_run(Run::new().add_text(format!("│ {text}")).italic()),
                );
            }
            NodeValue::ThematicBreak => {
                docx = docx.add_paragraph(Paragraph::new());
            }
            NodeValue::HtmlBlock(html) => {
                for src in extract_html_image_sources(&html.literal) {
                    if let Some(run) = docx_image_run(&src, &image_context) {
                        docx = docx.add_paragraph(Paragraph::new().add_run(run));
                    }
                }
            }
            NodeValue::Table(_) => {
                use docx_rs::{Table, TableCell, TableRow};
                // 收集所有行列数据
                let mut all_rows: Vec<Vec<String>> = Vec::new();
                for row_node in node.children() {
                    if !matches!(&row_node.data.borrow().value, NodeValue::TableRow(_)) {
                        continue;
                    }
                    let mut cells: Vec<String> = Vec::new();
                    for cell_node in row_node.children() {
                        if matches!(
                            &cell_node.data.borrow().value,
                            NodeValue::TableCell
                        ) {
                            cells.push(extract_text_from_node(cell_node));
                        }
                    }
                    if !cells.is_empty() {
                        all_rows.push(cells);
                    }
                }
                if all_rows.is_empty() {
                    // skip
                } else {
                    let col_count = all_rows.iter().map(|r| r.len()).max().unwrap_or(1);
                    let mut table = Table::new(vec![]);
                    for (row_idx, row_cells) in all_rows.iter().enumerate() {
                        let is_header = row_idx == 0;
                        let mut doc_cells: Vec<TableCell> = Vec::new();
                        for ci in 0..col_count {
                            let text = row_cells.get(ci).cloned().unwrap_or_default();
                            let mut run = Run::new().add_text(text);
                            if is_header {
                                run = run.bold();
                            }
                            doc_cells.push(
                                TableCell::new().add_paragraph(Paragraph::new().add_run(run)),
                            );
                        }
                        table = table.add_row(TableRow::new(doc_cells));
                    }
                    docx = docx.add_table(table);
                    docx = docx.add_paragraph(Paragraph::new());
                }
            }
            _ => {}
        }
    }

    let mut buf = Cursor::new(Vec::new());
    docx.build()
        .pack(&mut buf)
        .map_err(|e| format!("DOCX 打包失败: {e}"))?;
    Ok(buf.into_inner())
}

// ── 工具函数 ─────────────────────────────────────────────────────────────────

/// 将 HTML 中相对路径的 <img src="..."> 替换为 base64 data URI。
/// - `.inknote/` 开头（vault 根相对路径）→ 从 vault_root 解析
/// - 其他相对路径（如 `../.inknote/`）→ 从 note_dir 解析
fn embed_note_images(
    html: String,
    note_dir: &Path,
    vault_root: &Path,
    project_data: &Path,
) -> String {
    let mut result = String::with_capacity(html.len() * 2);
    let mut remaining = html.as_str();

    while let Some(pos) = remaining.find("src=\"") {
        result.push_str(&remaining[..pos + 5]); // 包含 src="
        remaining = &remaining[pos + 5..];

        if let Some(end) = remaining.find('"') {
            let src = &remaining[..end];
            let data_uri =
                if !src.starts_with("http") && !src.starts_with("data:") && !src.is_empty() {
                    let abs = resolve_export_asset(src, note_dir, vault_root, project_data);
                    std::fs::read(&abs).ok().map(|bytes| {
                        let ext = Path::new(src)
                            .extension()
                            .and_then(|e| e.to_str())
                            .unwrap_or("jpg")
                            .to_lowercase();
                        let mime = match ext.as_str() {
                            "png" => "image/png",
                            "gif" => "image/gif",
                            "webp" => "image/webp",
                            "svg" => "image/svg+xml",
                            _ => "image/jpeg",
                        };
                        format!("data:{mime};base64,{}", base64_encode(&bytes))
                    })
                } else {
                    None
                };

            if let Some(uri) = data_uri {
                result.push_str(&uri);
            } else {
                result.push_str(src);
            }
            result.push('"');
            remaining = &remaining[end + 1..];
        }
    }
    result.push_str(remaining);
    result
}

fn base64_encode(data: &[u8]) -> String {
    const CHARS: &[u8] = b"ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/";
    let mut out = String::with_capacity((data.len() + 2) / 3 * 4);
    for chunk in data.chunks(3) {
        let b0 = chunk[0];
        let b1 = if chunk.len() > 1 { chunk[1] } else { 0 };
        let b2 = if chunk.len() > 2 { chunk[2] } else { 0 };
        out.push(CHARS[((b0 >> 2) & 0x3f) as usize] as char);
        out.push(CHARS[(((b0 << 4) | (b1 >> 4)) & 0x3f) as usize] as char);
        if chunk.len() > 1 {
            out.push(CHARS[(((b1 << 2) | (b2 >> 6)) & 0x3f) as usize] as char);
        } else {
            out.push('=');
        }
        if chunk.len() > 2 {
            out.push(CHARS[(b2 & 0x3f) as usize] as char);
        } else {
            out.push('=');
        }
    }
    out
}

fn html_escape(s: &str) -> String {
    s.replace('&', "&amp;")
        .replace('<', "&lt;")
        .replace('>', "&gt;")
        .replace('"', "&quot;")
}

fn sanitize_filename(name: &str) -> String {
    let s: String = name
        .chars()
        .map(|c| {
            if c.is_alphanumeric() || c == '-' || c == '_' || c == ' ' {
                c
            } else {
                '_'
            }
        })
        .collect();
    let s = s.trim().to_string();
    if s.is_empty() {
        "untitled".to_string()
    } else {
        s
    }
}

fn load_notes_in_folder(
    fs: &trilobite_legacy::FsStorage,
    folder_path: &str,
) -> Result<Vec<trilobite_legacy::Note>, String> {
    let folder = if folder_path.is_empty() {
        None
    } else {
        Some(Path::new(folder_path).to_path_buf())
    };
    let metas = fs
        .list_notes(folder.as_deref())
        .map_err(|e| e.to_string())?;
    let mut notes: Vec<_> = metas
        .iter()
        .filter_map(|m| fs.read_note(&m.path).ok())
        .collect();
    notes.sort_by(|a, b| a.front_matter.title.cmp(&b.front_matter.title));
    Ok(notes)
}

// ── Tauri 命令：MD / HTML ────────────────────────────────────────────────────

#[tauri::command]
pub fn export_note_md(
    id: String,
    save_path: String,
    state: State<'_, AppState>,
) -> Result<(), String> {
    let note = {
        let vault = state.vault.lock().unwrap();
        let path = vault.fs.id_to_path(&id);
        vault.fs.read_note(&path).map_err(|e| e.to_string())?
    };
    let content = render_md_export(&note);
    std::fs::write(&save_path, content).map_err(|e| e.to_string())
}

#[tauri::command]
pub fn export_note_html(
    id: String,
    save_path: String,
    preprocessed_body: Option<String>,
    state: State<'_, AppState>,
) -> Result<(), String> {
    let (note, vault_root, project_data) = {
        let vault = state.vault.lock().unwrap();
        let path = vault.fs.id_to_path(&id);
        let note = vault.fs.read_note(&path).map_err(|e| e.to_string())?;
        let vault_root = vault.fs.notes_dir.clone();
        let project_data = crate::data_dir::project_dir(&state.app_data_dir, &vault.id);
        (note, vault_root, project_data)
    };
    let note_dir = note.path.parent().unwrap_or(Path::new(".")).to_path_buf();
    let content = render_html_export(&note, preprocessed_body.as_deref());
    let content = embed_note_images(content, &note_dir, &vault_root, &project_data);
    std::fs::write(&save_path, content).map_err(|e| e.to_string())
}

#[tauri::command]
pub fn export_folder_zip(
    folder_path: String,
    format: String, // "md" | "html"
    save_path: String,
    state: State<'_, AppState>,
) -> Result<(), String> {
    let notes = {
        let vault = state.vault.lock().unwrap();
        load_notes_in_folder(&vault.fs, &folder_path)?
    };

    let file = std::fs::File::create(&save_path).map_err(|e| e.to_string())?;
    let mut zip = zip::ZipWriter::new(file);
    let options = zip::write::SimpleFileOptions::default()
        .compression_method(zip::CompressionMethod::Deflated);

    let use_html = format == "html";
    for note in &notes {
        let safe_name = sanitize_filename(&note.front_matter.title);
        let ext = if use_html { "html" } else { "md" };
        let filename = format!("{safe_name}.{ext}");
        let content = if use_html {
            render_html_export(note, None)
        } else {
            render_md_export(note)
        };
        zip.start_file(&filename, options)
            .map_err(|e| e.to_string())?;
        zip.write_all(content.as_bytes())
            .map_err(|e| e.to_string())?;
    }

    zip.finish().map_err(|e| e.to_string())?;
    Ok(())
}

// ── Tauri 命令：DOCX ─────────────────────────────────────────────────────────

#[tauri::command]
pub fn export_note_docx(
    id: String,
    save_path: String,
    preprocessed_body: Option<String>,
    state: State<'_, AppState>,
) -> Result<(), String> {
    let (note, vault_root, project_data) = {
        let vault = state.vault.lock().unwrap();
        let path = vault.fs.id_to_path(&id);
        let note = vault.fs.read_note(&path).map_err(|e| e.to_string())?;
        (
            note,
            vault.fs.notes_dir.clone(),
            crate::data_dir::project_dir(&state.app_data_dir, &vault.id),
        )
    };
    let note_dir = note.path.parent().unwrap_or(Path::new("."));
    let body = preprocessed_body.as_deref().unwrap_or(&note.body);
    let bytes = build_docx_bytes(&note, body, note_dir, &vault_root, &project_data)?;
    std::fs::write(&save_path, bytes).map_err(|e| e.to_string())
}

#[tauri::command]
pub fn export_folder_docx_zip(
    folder_path: String,
    save_path: String,
    state: State<'_, AppState>,
) -> Result<(), String> {
    let (notes, vault_root, project_data) = {
        let vault = state.vault.lock().unwrap();
        (
            load_notes_in_folder(&vault.fs, &folder_path)?,
            vault.fs.notes_dir.clone(),
            crate::data_dir::project_dir(&state.app_data_dir, &vault.id),
        )
    };

    let file = std::fs::File::create(&save_path).map_err(|e| e.to_string())?;
    let mut zip = zip::ZipWriter::new(file);
    let options = zip::write::SimpleFileOptions::default()
        .compression_method(zip::CompressionMethod::Deflated);

    for note in &notes {
        let safe_name = sanitize_filename(&note.front_matter.title);
        let filename = format!("{safe_name}.docx");
        let note_dir = note.path.parent().unwrap_or(Path::new("."));
        let bytes = build_docx_bytes(note, &note.body, note_dir, &vault_root, &project_data)?;
        zip.start_file(&filename, options)
            .map_err(|e| e.to_string())?;
        zip.write_all(&bytes).map_err(|e| e.to_string())?;
    }

    zip.finish().map_err(|e| e.to_string())?;
    Ok(())
}

// ── Tauri 命令：PDF（返回 HTML 字符串供前端 print） ──────────────────────────

#[tauri::command]
pub fn render_note_for_print(
    id: String,
    preprocessed_body: Option<String>,
    state: State<'_, AppState>,
) -> Result<String, String> {
    let note = {
        let vault = state.vault.lock().unwrap();
        let path = vault.fs.id_to_path(&id);
        vault.fs.read_note(&path).map_err(|e| e.to_string())?
    };
    Ok(render_print_html_export(
        &note,
        preprocessed_body.as_deref(),
    ))
}

#[tauri::command]
pub fn render_folder_for_print(
    folder_path: String,
    state: State<'_, AppState>,
) -> Result<String, String> {
    let notes = {
        let vault = state.vault.lock().unwrap();
        load_notes_in_folder(&vault.fs, &folder_path)?
    };

    let mut toc_items = String::new();
    let mut sections = String::new();

    for (i, note) in notes.iter().enumerate() {
        let anchor = format!("chapter-{i}");
        let title = html_escape(&note.front_matter.title);
        toc_items.push_str(&format!("<li><a href=\"#{anchor}\">{title}</a></li>\n"));

        let page_break = if i == 0 {
            ""
        } else {
            " style=\"page-break-before:always\""
        };
        let body = render_html_body(note, None);
        sections.push_str(&format!(
            "<section id=\"{anchor}\"{page_break}>\n<h1>{title}</h1>\n{body}\n</section>\n"
        ));
    }

    let print_button = r#"<div class="no-print" style="text-align:center;margin:2em 0">
<button onclick="window.print()" style="padding:10px 24px;background:#0366d6;color:#fff;border:none;border-radius:6px;font-size:14px;cursor:pointer">打印 / 保存为 PDF</button>
</div>"#;

    let body_html = format!(
        r#"<div class="no-print" style="max-width:800px;margin:2em auto;padding:0 24px">
<h2>目录</h2>
<ol style="line-height:2">{toc_items}</ol>
{print_button}
</div>
{sections}"#
    );

    let extra_css = "<style>@media print{.no-print{display:none}.chapter,[id^='chapter-']{page-break-before:always}}</style>";
    let full_title = if notes.is_empty() {
        "文集".to_string()
    } else {
        format!("文集（{} 篇）", notes.len())
    };

    Ok(format!(
        "{}{}",
        extra_css,
        html_page_template(&full_title, &body_html, true)
    ))
}

// ── Tauri 命令：写 HTML 临时文件 + shell 打开系统浏览器（PDF 打印入口） ────────

fn write_temp_html(html: &str, filename: &str) -> Result<String, String> {
    let temp_path = std::env::temp_dir().join(filename);
    std::fs::write(&temp_path, html).map_err(|e| e.to_string())?;
    Ok(format!("file://{}", temp_path.display()))
}

#[tauri::command]
pub fn open_note_print_preview(
    id: String,
    preprocessed_body: Option<String>,
    state: State<'_, AppState>,
    app: tauri::AppHandle,
) -> Result<(), String> {
    use tauri_plugin_shell::ShellExt;

    let (note, vault_root, project_data) = {
        let vault = state.vault.lock().unwrap();
        let path = vault.fs.id_to_path(&id);
        let note = vault.fs.read_note(&path).map_err(|e| e.to_string())?;
        let vault_root = vault.fs.notes_dir.clone();
        let project_data = crate::data_dir::project_dir(&state.app_data_dir, &vault.id);
        (note, vault_root, project_data)
    };
    let note_dir = note.path.parent().unwrap_or(Path::new(".")).to_path_buf();
    let html = render_print_html_export(&note, preprocessed_body.as_deref());
    let html = embed_note_images(html, &note_dir, &vault_root, &project_data);
    let safe = sanitize_filename(&note.front_matter.title);
    let file_url = write_temp_html(&html, &format!("inknote-print-{safe}.html"))?;
    app.shell().open(&file_url, None).map_err(|e| e.to_string())
}

#[tauri::command]
pub fn open_folder_print_preview(
    folder_path: String,
    state: State<'_, AppState>,
    app: tauri::AppHandle,
) -> Result<(), String> {
    use tauri_plugin_shell::ShellExt;

    let (notes, vault_root, project_data) = {
        let vault = state.vault.lock().unwrap();
        let notes = load_notes_in_folder(&vault.fs, &folder_path)?;
        let vault_root = vault.fs.notes_dir.clone();
        let project_data = crate::data_dir::project_dir(&state.app_data_dir, &vault.id);
        (notes, vault_root, project_data)
    };

    // 直接复用 render_folder_for_print 的 HTML 构建逻辑
    let mut toc_items = String::new();
    let mut sections = String::new();
    for (i, note) in notes.iter().enumerate() {
        let anchor = format!("chapter-{i}");
        let title = html_escape(&note.front_matter.title);
        toc_items.push_str(&format!("<li><a href=\"#{anchor}\">{title}</a></li>\n"));
        let page_break = if i == 0 {
            ""
        } else {
            " style=\"page-break-before:always\""
        };
        let note_dir = note.path.parent().unwrap_or(Path::new(".")).to_path_buf();
        let body = embed_note_images(render_html_body(note, None), &note_dir, &vault_root, &project_data);
        sections.push_str(&format!(
            "<section id=\"{anchor}\"{page_break}>\n<h1>{title}</h1>\n{body}\n</section>\n"
        ));
    }
    let print_button = r#"<div class="no-print" style="text-align:center;margin:2em 0">
<button onclick="window.print()" style="padding:10px 24px;background:#0366d6;color:#fff;border:none;border-radius:6px;font-size:14px;cursor:pointer">打印 / 保存为 PDF</button>
</div>"#;
    let body_html = format!(
        r#"<div class="no-print" style="max-width:800px;margin:2em auto;padding:0 24px">
<h2>目录</h2><ol style="line-height:2">{toc_items}</ol>{print_button}
</div>{sections}"#
    );
    let extra_css = "<style>@media print{.no-print{display:none}}</style>";
    let count = notes.len();
    let full_title = if count == 0 {
        "文集".to_string()
    } else {
        format!("文集（{count} 篇）")
    };
    let html = format!(
        "{extra_css}{}",
        html_page_template(&full_title, &body_html, true)
    );

    let file_url = write_temp_html(&html, "inknote-folder-print.html")?;
    app.shell().open(&file_url, None).map_err(|e| e.to_string())
}

// ── 手写笔记专用导出 ─────────────────────────────────────────────────────────

#[tauri::command]
pub fn export_hw_svg(
    note_id: String,
    save_path: String,
    state: State<'_, AppState>,
) -> Result<(), String> {
    let vault = state.vault.lock().unwrap();
    let note_path = vault.fs.id_to_path(&note_id);
    let note = vault.fs.read_note(&note_path).map_err(|e| e.to_string())?;
    let annotation = note.front_matter.annotation.ok_or("笔记无批注数据")?;
    let svg_abs = vault.fs.notes_dir.join(Path::new(&annotation.svg_path));
    drop(vault);
    let content = std::fs::read_to_string(&svg_abs).map_err(|e| e.to_string())?;
    std::fs::write(&save_path, content).map_err(|e| e.to_string())
}

#[tauri::command]
pub fn open_hw_print_preview(
    note_id: String,
    state: State<'_, AppState>,
    app: tauri::AppHandle,
) -> Result<(), String> {
    use tauri_plugin_shell::ShellExt;
    let (title, svg_content) = {
        let vault = state.vault.lock().unwrap();
        let note_path = vault.fs.id_to_path(&note_id);
        let note = vault.fs.read_note(&note_path).map_err(|e| e.to_string())?;
        let title = note.front_matter.title.clone();
        let annotation = note.front_matter.annotation.ok_or("笔记无批注数据")?;
        let svg_abs = vault.fs.notes_dir.join(Path::new(&annotation.svg_path));
        let svg = std::fs::read_to_string(&svg_abs).map_err(|e| e.to_string())?;
        (title, svg)
    };
    let print_button = r#"<div class="no-print" style="text-align:center;margin:2em 0 1em">
<button onclick="window.print()" style="padding:10px 24px;background:#0366d6;color:#fff;border:none;border-radius:6px;font-size:14px;cursor:pointer">打印 / 保存为 PDF</button>
</div>"#;
    let title_escaped = html_escape(&title);
    let html = format!(
        r#"<!DOCTYPE html><html><head><meta charset="utf-8"><title>{title_escaped}</title>
<style>body{{margin:0 auto;max-width:1000px;padding:24px;font-family:sans-serif}}
svg{{max-width:100%;height:auto;display:block;border:1px solid #eee}}
h1{{color:#333;margin-bottom:16px}}
@media print{{.no-print{{display:none}}body{{padding:0;max-width:none}}}}</style>
</head><body>
{print_button}
<h1>{title_escaped}</h1>
{svg_content}
</body></html>"#
    );
    let safe = sanitize_filename(&title);
    let file_url = write_temp_html(&html, &format!("inknote-hw-print-{safe}.html"))?;
    app.shell().open(&file_url, None).map_err(|e| e.to_string())
}

#[tauri::command]
pub fn open_hw_print_html(
    note_id: String,
    svg_content: String,
    state: State<'_, AppState>,
    app: tauri::AppHandle,
) -> Result<(), String> {
    use tauri_plugin_shell::ShellExt;
    let title = {
        let vault = state.vault.lock().unwrap();
        let note_path = vault.fs.id_to_path(&note_id);
        let note = vault.fs.read_note(&note_path).map_err(|e| e.to_string())?;
        note.front_matter.title.clone()
    };
    let print_button = r#"<div class="no-print" style="text-align:center;margin:2em 0 1em">
<button onclick="window.print()" style="padding:10px 24px;background:#0366d6;color:#fff;border:none;border-radius:6px;font-size:14px;cursor:pointer">打印 / 保存为 PDF</button>
</div>"#;
    let title_escaped = html_escape(&title);
    let html = format!(
        r#"<!DOCTYPE html><html><head><meta charset="utf-8"><title>{title_escaped}</title>
<style>body{{margin:0 auto;max-width:1000px;padding:24px;font-family:sans-serif}}
svg{{max-width:100%;height:auto;display:block;border:1px solid #eee}}
h1{{color:#333;margin-bottom:16px}}
@media print{{.no-print{{display:none}}body{{padding:0;max-width:none}}}}</style>
</head><body>
{print_button}
<h1>{title_escaped}</h1>
{svg_content}
</body></html>"#
    );
    let safe = sanitize_filename(&title);
    let file_url = write_temp_html(&html, &format!("inknote-hw-print-{safe}.html"))?;
    app.shell().open(&file_url, None).map_err(|e| e.to_string())
}

#[tauri::command]
pub fn save_bytes_to_file(path: String, bytes: Vec<u8>) -> Result<(), String> {
    std::fs::write(&path, bytes).map_err(|e| e.to_string())
}

#[cfg(test)]
mod tests {
    use super::*;
    use chrono::Utc;
    use std::io::Read;

    fn png_bytes() -> Vec<u8> {
        let mut cursor = Cursor::new(Vec::new());
        image::DynamicImage::new_rgba8(4, 3)
            .write_to(&mut cursor, image::ImageFormat::Png)
            .unwrap();
        cursor.into_inner()
    }

    #[test]
    fn docx_embeds_markdown_and_pre_rendered_images() {
        let root = std::env::temp_dir().join(format!("inknote-docx-test-{}", uuid::Uuid::new_v4()));
        let note_dir = root.join("notes");
        std::fs::create_dir_all(&note_dir).unwrap();
        let png = png_bytes();
        std::fs::write(note_dir.join("local.png"), &png).unwrap();
        let data_uri = format!(
            "data:image/png;base64,{}",
            base64::engine::general_purpose::STANDARD.encode(&png)
        );
        let body = format!(
            "普通图片：![本地](local.png)\n\n<div class=\"diagram-image\"><img src=\"{data_uri}\" alt=\"Diagram\"></div>"
        );
        let now = Utc::now();
        let note = trilobite_legacy::Note {
            id: "notes/test.md".into(),
            path: note_dir.join("test.md"),
            front_matter: trilobite_legacy::FrontMatter {
                title: "图片导出测试".into(),
                ..Default::default()
            },
            body: body.clone(),
            created_at: now,
            updated_at: now,
        };

        let bytes = build_docx_bytes(&note, &body, &note_dir, &root, &root).unwrap();
        let mut archive = zip::ZipArchive::new(Cursor::new(bytes)).unwrap();
        let media_count = (0..archive.len())
            .filter_map(|index| {
                archive
                    .by_index(index)
                    .ok()
                    .map(|file| file.name().to_string())
            })
            .filter(|name| name.starts_with("word/media/"))
            .count();
        assert_eq!(media_count, 2);

        let mut document_xml = String::new();
        archive
            .by_name("word/document.xml")
            .unwrap()
            .read_to_string(&mut document_xml)
            .unwrap();
        assert_eq!(document_xml.matches("<w:drawing>").count(), 2);
        let _ = std::fs::remove_dir_all(root);
    }

    #[test]
    fn html_image_source_parser_accepts_both_quote_styles() {
        let sources = extract_html_image_sources(
            "<div><img src=\"one.png\"><img class='x' src='two.png'></div>",
        );
        assert_eq!(sources, vec!["one.png", "two.png"]);
    }
}

// ── Tauri 命令：LaTeX 导出辅助 ───────────────────────────────────────────────

/// 读取笔记信息，返回前端调用 sidecar /export/latex/stream 所需的参数。
///
/// 前端拿到这些参数后，直接向 sidecar SSE 端点 POST，订阅进度流；
/// 编译完成后再调 `export_latex_save` 将临时文件拷贝到用户选定目录。
#[tauri::command]
pub fn get_note_latex_info(
    id: String,
    state: State<'_, AppState>,
) -> Result<serde_json::Value, String> {
    let vault = state.vault.lock().unwrap();
    let path = vault.fs.id_to_path(&id);
    let note = vault.fs.read_note(&path).map_err(|e| e.to_string())?;
    let vault_root = vault.fs.notes_dir.to_string_lossy().into_owned();
    let project_id = vault.id.clone();
    drop(vault);
    let note_dir = note
        .path
        .parent()
        .unwrap_or(std::path::Path::new("."))
        .to_string_lossy()
        .into_owned();
    let scratch_dir = crate::data_dir::project_subdir(&state.app_data_dir, &project_id, "scratch")
        .join("latex")
        .to_string_lossy()
        .into_owned();

    Ok(serde_json::json!({
        "note_id": id,
        "markdown_body": note.body,
        "note_title": note.front_matter.title,
        "vault_root": vault_root,
        "note_dir": note_dir,
        "scratch_dir": scratch_dir,
    }))
}

/// 将编译产物（.tex + .pdf）从 agent-scratch 拷贝到用户选定目录。
///
/// 编译由 Python sidecar 完成，临时文件路径从 SSE result 事件获取后由前端传入。
#[tauri::command]
pub fn export_latex_save(
    tex_src: String,  // sidecar 返回的临时 .tex 绝对路径
    pdf_src: String,  // sidecar 返回的临时 .pdf 绝对路径（可为空字符串）
    save_dir: String, // 用户通过 dialog 选择的目标目录
    file_stem: String, // 不含扩展名的文件名（通常是笔记标题）
) -> Result<serde_json::Value, String> {
    use std::path::Path;

    let save_dir_path = Path::new(&save_dir);
    std::fs::create_dir_all(save_dir_path).map_err(|e| e.to_string())?;

    let safe_stem = sanitize_filename(&file_stem);
    let stem = if safe_stem.is_empty() { "note".to_string() } else { safe_stem };

    // 拷贝 .tex
    let tex_dst = save_dir_path.join(format!("{stem}.tex"));
    std::fs::copy(&tex_src, &tex_dst)
        .map_err(|e| format!("拷贝 .tex 失败: {e}"))?;

    // 拷贝 .pdf（如果存在）
    let pdf_dst = if !pdf_src.is_empty() && Path::new(&pdf_src).exists() {
        let dst = save_dir_path.join(format!("{stem}.pdf"));
        std::fs::copy(&pdf_src, &dst).map_err(|e| format!("拷贝 .pdf 失败: {e}"))?;
        dst.to_string_lossy().into_owned()
    } else {
        String::new()
    };

    Ok(serde_json::json!({
        "tex_path": tex_dst.to_string_lossy().as_ref(),
        "pdf_path": pdf_dst,
    }))
}
