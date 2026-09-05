use anyhow::{Context, Result};
use inknote_core::SourceType;
use scraper::{Html, Selector};
use serde::{Deserialize, Serialize};
use url::Url;

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct RawContent {
    pub title: String,
    pub text: String,
    pub url: String,
    pub source_type: SourceType,
}

pub async fn extract_from_url(url: &str) -> Result<RawContent> {
    let parsed = Url::parse(url).context("invalid URL")?;

    let html = reqwest::Client::builder()
        .user_agent("Mozilla/5.0 (compatible; InkNote/0.1)")
        .build()?
        .get(parsed.as_str())
        .send()
        .await
        .context("HTTP request failed")?
        .text()
        .await
        .context("failed to read response body")?;

    tracing::debug!(url, "fetched {} bytes", html.len());

    let title = extract_title(&html).unwrap_or_else(|| url.to_string());
    let text = extract_main_markdown(&html);

    Ok(RawContent {
        title,
        text,
        url: url.to_string(),
        source_type: SourceType::Webpage,
    })
}

fn extract_title(html: &str) -> Option<String> {
    let doc = Html::parse_document(html);

    // og:title 优先（通常比 <title> 更干净）
    let og = Selector::parse(r#"meta[property="og:title"]"#).ok()?;
    if let Some(el) = doc.select(&og).next() {
        let t = el.value().attr("content").unwrap_or("").trim().to_string();
        if !t.is_empty() {
            return Some(t);
        }
    }

    // 回退到 <title>
    let title_sel = Selector::parse("title").ok()?;
    doc.select(&title_sel)
        .next()
        .map(|el| el.text().collect::<String>().trim().to_string())
        .filter(|t| !t.is_empty())
}

/// 按优先级依次尝试语义化容器，取第一个内容量足够的。
/// 回退到整个 <body>，最后回退到全文档。
fn extract_main_markdown(html: &str) -> String {
    let doc = Html::parse_document(html);

    for candidate in &[
        "article",
        "main",
        r#"[role="main"]"#,
        ".post-content",
        ".article-body",
        ".entry-content",
        "#content",
        ".content",
        "body",
    ] {
        if let Ok(sel) = Selector::parse(candidate) {
            if let Some(el) = doc.select(&sel).next() {
                let markdown = element_to_markdown(el);
                if markdown.len() > 300 {
                    return markdown;
                }
            }
        }
    }

    // 最终回退：整个文档
    element_to_markdown(doc.root_element())
}

fn element_to_markdown(root: scraper::ElementRef) -> String {
    let mut blocks = Vec::new();

    for node in root.descendants() {
        let Some(el) = scraper::ElementRef::wrap(node) else {
            continue;
        };
        let tag = el.value().name();
        if is_skip_element(el)
            || has_block_ancestor(el, root)
            || (is_fallback_container_tag(tag) && has_fallback_container_ancestor(el, root))
        {
            continue;
        }

        let block = match tag {
            "h1" => markdown_heading(el, 1),
            "h2" => markdown_heading(el, 2),
            "h3" => markdown_heading(el, 3),
            "h4" => markdown_heading(el, 4),
            "h5" => markdown_heading(el, 5),
            "h6" => markdown_heading(el, 6),
            "p" => markdown_paragraph(el),
            "li" => markdown_list_item(el),
            "blockquote" => markdown_quote(el),
            "pre" => markdown_code_block(el),
            "table" => markdown_table(el),
            "figure" => markdown_figure(el),
            "img" => markdown_image(el),
            "hr" => Some("---".to_string()),
            "dt" => markdown_definition_term(el),
            "dd" => markdown_definition_detail(el),
            "div" | "section" => markdown_fallback_container(el),
            _ => None,
        };

        if let Some(block) = block {
            if !block.is_empty() {
                blocks.push(block);
            }
        }
    }

    if blocks.is_empty() {
        collect_text(root)
    } else {
        blocks.join("\n\n")
    }
}

fn collect_text(el: scraper::ElementRef) -> String {
    let mut parts: Vec<&str> = Vec::new();
    for node in el.descendants() {
        if let Some(text) = node.value().as_text() {
            // 检查祖先是否包含需要跳过的标签
            let in_skip = node.ancestors().any(|ancestor| {
                ancestor
                    .value()
                    .as_element()
                    .map(|e| is_skip_tag(e.name()))
                    .unwrap_or(false)
            });
            if !in_skip {
                let s = text.trim();
                if !s.is_empty() {
                    parts.push(s);
                }
            }
        }
    }
    normalize_spaces(&parts.join(" "))
}

fn collect_inline_markdown(el: scraper::ElementRef) -> String {
    let mut output = String::new();
    for child in el.children() {
        append_inline_node(child, &mut output);
    }
    normalize_inline_markdown(&output)
}

fn append_inline_node(node: ego_tree::NodeRef<'_, scraper::node::Node>, output: &mut String) {
    if let Some(text) = node.value().as_text() {
        output.push_str(text);
        return;
    }

    let Some(el) = scraper::ElementRef::wrap(node) else {
        return;
    };
    let tag = el.value().name();
    if is_skip_element(el) {
        return;
    }

    match tag {
        "br" => output.push('\n'),
        "img" => {
            if let Some(image) = markdown_image(el) {
                output.push_str(&image);
            }
        }
        "a" => {
            let text = collect_inline_markdown(el);
            let href = el.value().attr("href").unwrap_or("").trim();
            if !text.is_empty() && !href.is_empty() {
                output.push_str(&format!("[{text}]({href})"));
            } else {
                output.push_str(&text);
            }
        }
        "strong" | "b" => {
            let text = collect_inline_markdown(el);
            if !text.is_empty() {
                output.push_str(&format!("**{text}**"));
            }
        }
        "em" | "i" => {
            let text = collect_inline_markdown(el);
            if !text.is_empty() {
                output.push_str(&format!("*{text}*"));
            }
        }
        "code" => {
            let text = collect_text(el);
            if !text.is_empty() {
                output.push_str(&format!("`{}`", text.replace('`', "\\`")));
            }
        }
        "sup" | "sub" => {
            let text = collect_inline_markdown(el);
            if !text.is_empty() {
                output.push_str(&text);
            }
        }
        _ => {
            for child in el.children() {
                append_inline_node(child, output);
            }
        }
    }
}

fn markdown_heading(el: scraper::ElementRef, level: usize) -> Option<String> {
    let text = collect_inline_markdown(el);
    (!text.is_empty()).then(|| format!("{} {}", "#".repeat(level), text))
}

fn markdown_paragraph(el: scraper::ElementRef) -> Option<String> {
    let text = collect_inline_markdown(el);
    (!text.is_empty()).then_some(text)
}

fn markdown_list_item(el: scraper::ElementRef) -> Option<String> {
    let text = collect_inline_markdown(el);
    (!text.is_empty()).then(|| format!("- {text}"))
}

fn markdown_quote(el: scraper::ElementRef) -> Option<String> {
    let text = collect_text(el);
    (!text.is_empty()).then(|| {
        text.lines()
            .map(|line| format!("> {}", line.trim()))
            .collect::<Vec<_>>()
            .join("\n")
    })
}

fn markdown_code_block(el: scraper::ElementRef) -> Option<String> {
    let text = el.text().collect::<Vec<_>>().join("");
    let text = text.trim();
    (!text.is_empty()).then(|| format!("```\n{text}\n```"))
}

fn markdown_table(el: scraper::ElementRef) -> Option<String> {
    let row_sel = Selector::parse("tr").ok()?;
    let cell_sel = Selector::parse("th, td").ok()?;
    let rows = el
        .select(&row_sel)
        .map(|row| {
            row.select(&cell_sel)
                .map(collect_text)
                .filter(|text| !text.is_empty())
                .collect::<Vec<_>>()
        })
        .filter(|cells| !cells.is_empty())
        .collect::<Vec<_>>();

    if rows.is_empty() {
        return None;
    }

    let mut lines = Vec::new();
    lines.push(format!("| {} |", rows[0].join(" | ")));
    lines.push(format!(
        "| {} |",
        rows[0]
            .iter()
            .map(|_| "---")
            .collect::<Vec<_>>()
            .join(" | ")
    ));
    for row in rows.iter().skip(1) {
        lines.push(format!("| {} |", row.join(" | ")));
    }
    Some(lines.join("\n"))
}

fn markdown_figure(el: scraper::ElementRef) -> Option<String> {
    let img_sel = Selector::parse("img").ok()?;
    let caption_sel = Selector::parse("figcaption").ok()?;
    let mut parts = el
        .select(&img_sel)
        .filter_map(markdown_image)
        .collect::<Vec<_>>();

    if let Some(caption) = el
        .select(&caption_sel)
        .next()
        .map(collect_inline_markdown)
        .filter(|text| !text.is_empty())
    {
        parts.push(format!("_{caption}_"));
    }

    (!parts.is_empty()).then(|| parts.join("\n\n"))
}

fn markdown_image(el: scraper::ElementRef) -> Option<String> {
    let src = el
        .value()
        .attr("src")
        .or_else(|| el.value().attr("data-src"))
        .or_else(|| el.value().attr("data-original"))
        .map(str::trim)
        .filter(|src| !src.is_empty())?;
    let alt = el.value().attr("alt").unwrap_or("").trim();
    Some(format!("![{alt}]({src})"))
}

fn markdown_definition_term(el: scraper::ElementRef) -> Option<String> {
    let text = collect_inline_markdown(el);
    (!text.is_empty()).then(|| format!("**{text}**"))
}

fn markdown_definition_detail(el: scraper::ElementRef) -> Option<String> {
    let text = collect_inline_markdown(el);
    (!text.is_empty()).then(|| format!(": {text}"))
}

fn markdown_fallback_container(el: scraper::ElementRef) -> Option<String> {
    if has_descendant_markdown_block(el) {
        return None;
    }
    let text = collect_inline_markdown(el);
    (!text.is_empty()).then_some(text)
}

fn has_descendant_markdown_block(el: scraper::ElementRef) -> bool {
    el.descendants().skip(1).any(|node| {
        scraper::ElementRef::wrap(node)
            .map(|child| !is_skip_element(child) && is_markdown_block_tag(child.value().name()))
            .unwrap_or(false)
    })
}

fn has_block_ancestor(el: scraper::ElementRef, root: scraper::ElementRef) -> bool {
    let mut ancestors = el.ancestors().skip(1);
    while let Some(node) = ancestors.next() {
        if node.id() == root.id() {
            return false;
        }
        if node
            .value()
            .as_element()
            .map(|e| is_markdown_block_tag(e.name()))
            .unwrap_or(false)
        {
            return true;
        }
    }
    false
}

fn is_markdown_block_tag(tag: &str) -> bool {
    matches!(
        tag,
        "h1" | "h2"
            | "h3"
            | "h4"
            | "h5"
            | "h6"
            | "p"
            | "li"
            | "blockquote"
            | "pre"
            | "table"
            | "figure"
            | "img"
            | "hr"
            | "dt"
            | "dd"
    )
}

fn is_fallback_container_tag(tag: &str) -> bool {
    matches!(tag, "div" | "section")
}

fn has_fallback_container_ancestor(el: scraper::ElementRef, root: scraper::ElementRef) -> bool {
    let mut ancestors = el.ancestors().skip(1);
    while let Some(node) = ancestors.next() {
        if node.id() == root.id() {
            return false;
        }
        if node
            .value()
            .as_element()
            .map(|e| is_fallback_container_tag(e.name()))
            .unwrap_or(false)
        {
            return true;
        }
    }
    false
}

fn is_skip_element(el: scraper::ElementRef) -> bool {
    is_skip_tag(el.value().name())
        || el
            .value()
            .attr("aria-hidden")
            .map(|v| v == "true")
            .unwrap_or(false)
        || el
            .value()
            .attr("class")
            .map(has_noise_class)
            .unwrap_or(false)
}

fn is_skip_tag(tag: &str) -> bool {
    matches!(
        tag,
        "script"
            | "style"
            | "nav"
            | "header"
            | "footer"
            | "aside"
            | "noscript"
            | "button"
            | "svg"
            | "form"
            | "input"
            | "select"
            | "textarea"
    )
}

fn has_noise_class(class_name: &str) -> bool {
    class_name.split_ascii_whitespace().any(|name| {
        let name = name.to_ascii_lowercase();
        matches!(
            name.as_str(),
            "ad" | "ads"
                | "advertisement"
                | "banner"
                | "cookie"
                | "share"
                | "social"
                | "related"
                | "recommend"
                | "recommended"
                | "sidebar"
                | "toolbar"
        ) || name.contains("advert")
            || name.contains("cookie")
            || name.contains("share")
            || name.contains("related")
    })
}

fn normalize_spaces(text: &str) -> String {
    text.split_whitespace().collect::<Vec<_>>().join(" ")
}

fn normalize_inline_markdown(text: &str) -> String {
    text.lines()
        .map(normalize_spaces)
        .filter(|line| !line.is_empty())
        .collect::<Vec<_>>()
        .join("\n")
}

#[cfg(test)]
mod tests {
    use super::*;

    fn article_markdown(fragment: &str) -> String {
        let doc = Html::parse_fragment(fragment);
        let sel = Selector::parse("article").unwrap();
        element_to_markdown(doc.select(&sel).next().unwrap())
    }

    #[test]
    fn converts_common_article_html_to_markdown() {
        let markdown = article_markdown(
            r#"
            <article>
              <h1>Title <em>One</em></h1>
              <p>Read <strong>this</strong> <a href="https://example.com">link</a>.</p>
              <figure>
                <img src="/hero.png" alt="Hero">
                <figcaption>Hero caption</figcaption>
              </figure>
              <hr>
              <dl><dt>Term</dt><dd>Definition</dd></dl>
            </article>
            "#,
        );

        assert!(markdown.contains("# Title *One*"));
        assert!(markdown.contains("Read **this** [link](https://example.com)."));
        assert!(markdown.contains("![Hero](/hero.png)"));
        assert!(markdown.contains("_Hero caption_"));
        assert!(markdown.contains("---"));
        assert!(markdown.contains("**Term**"));
        assert!(markdown.contains(": Definition"));
    }

    #[test]
    fn uses_div_as_fallback_without_flattening_real_blocks() {
        let markdown = article_markdown(
            r#"
            <article>
              <div class="standfirst">Plain div intro</div>
              <section><p>Structured paragraph</p></section>
            </article>
            "#,
        );

        assert!(markdown.contains("Plain div intro"));
        assert!(markdown.contains("Structured paragraph"));
        assert_eq!(markdown.matches("Structured paragraph").count(), 1);
    }
}
