use std::collections::{HashMap, HashSet};

use serde::Serialize;
use tauri::State;

use crate::state::AppState;

#[derive(Debug, Clone, Serialize)]
pub struct NoteLinkNode {
    pub id: String,
    pub title: String,
    pub path: String,
    pub tags: Vec<String>,
}

#[derive(Debug, Clone, Serialize)]
pub struct NoteLinkEdge {
    pub source_id: String,
    pub target_id: Option<String>,
    pub target: String,
    pub display_text: String,
}

#[derive(Debug, Serialize)]
pub struct NoteLinkGraph {
    pub nodes: Vec<NoteLinkNode>,
    pub edges: Vec<NoteLinkEdge>,
}

#[derive(Debug, PartialEq, Eq)]
struct ParsedWikiLink {
    target: String,
    display_text: String,
}

fn parse_wiki_links(markdown: &str) -> Vec<ParsedWikiLink> {
    let mut links = Vec::new();
    let visible_markdown = markdown_without_code(markdown);
    let mut rest = visible_markdown.as_str();
    while let Some(start) = rest.find("[[") {
        rest = &rest[start + 2..];
        let Some(end) = rest.find("]]") else { break };
        let inner = &rest[..end];
        rest = &rest[end + 2..];
        let (target_with_heading, alias) = inner
            .split_once('|')
            .map_or((inner, None), |(target, alias)| (target, Some(alias)));
        let target = target_with_heading.split('#').next().unwrap_or("").trim();
        if target.is_empty() {
            continue;
        }
        let display_text = alias
            .map(str::trim)
            .filter(|s| !s.is_empty())
            .unwrap_or(target);
        links.push(ParsedWikiLink {
            target: target.to_string(),
            display_text: display_text.to_string(),
        });
    }
    links
}

fn markdown_without_code(markdown: &str) -> String {
    let mut visible = String::with_capacity(markdown.len());
    let mut fence: Option<&str> = None;
    for line in markdown.lines() {
        let trimmed = line.trim_start();
        let marker = if trimmed.starts_with("```") {
            Some("```")
        } else if trimmed.starts_with("~~~") {
            Some("~~~")
        } else {
            None
        };
        if let Some(marker) = marker {
            if fence == Some(marker) {
                fence = None;
            } else if fence.is_none() {
                fence = Some(marker);
            }
            visible.push('\n');
            continue;
        }
        if fence.is_some() {
            visible.push('\n');
            continue;
        }

        let mut in_inline_code = false;
        for ch in line.chars() {
            if ch == '`' {
                in_inline_code = !in_inline_code;
                visible.push(' ');
            } else if in_inline_code {
                visible.push(' ');
            } else {
                visible.push(ch);
            }
        }
        visible.push('\n');
    }
    visible
}

fn normalize_target(value: &str) -> String {
    let normalized = value.trim().replace('\\', "/").to_lowercase();
    let path = normalized.strip_suffix(".md").unwrap_or(&normalized);
    let mut components = Vec::new();
    for component in path.split('/') {
        match component {
            "" | "." => {}
            ".." if components.last().is_some_and(|part| *part != "..") => {
                components.pop();
            }
            ".." => components.push(component),
            _ => components.push(component),
        }
    }
    components.join("/")
}

fn add_candidate(candidates: &mut HashMap<String, Vec<String>>, candidate: String, note_id: &str) {
    if candidate.is_empty() {
        return;
    }
    let matches = candidates.entry(candidate).or_default();
    if !matches.iter().any(|id| id == note_id) {
        matches.push(note_id.to_string());
    }
}

fn resolve_target(
    source_id: &str,
    target: &str,
    exact: &HashMap<String, String>,
    candidates: &HashMap<String, Vec<String>>,
) -> Option<String> {
    let normalized = normalize_target(target);
    let source_normalized = normalize_target(source_id);
    let local_target = source_normalized
        .rsplit_once('/')
        .map(|(parent, _)| normalize_target(&format!("{parent}/{normalized}")));
    local_target
        .as_ref()
        .and_then(|target| exact.get(target))
        .cloned()
        .or_else(|| exact.get(&normalized).cloned())
        .or_else(|| {
            candidates
                .get(&normalized)
                .and_then(|matches| (matches.len() == 1).then(|| matches[0].clone()))
        })
}

#[tauri::command]
pub fn get_note_link_graph(state: State<'_, AppState>) -> Result<NoteLinkGraph, String> {
    let vault = state.vault.lock().unwrap();
    let metadata = vault
        .fs
        .list_notes(None)
        .map_err(|error| error.to_string())?;
    let nodes: Vec<NoteLinkNode> = metadata
        .iter()
        .map(|note| NoteLinkNode {
            id: note.id.clone(),
            title: note.title.clone(),
            path: note.path.to_string_lossy().into_owned(),
            tags: note.tags.clone(),
        })
        .collect();

    let mut exact = HashMap::<String, String>::new();
    let mut candidates = HashMap::<String, Vec<String>>::new();
    for note in &metadata {
        let normalized_id = normalize_target(&note.id);
        exact.insert(normalized_id.clone(), note.id.clone());
        if let Some(file) = normalized_id.rsplit('/').next() {
            add_candidate(&mut candidates, file.to_string(), &note.id);
        }
        add_candidate(&mut candidates, note.title.trim().to_lowercase(), &note.id);
    }

    let mut edges = Vec::new();
    let mut seen = HashSet::<(String, String)>::new();
    for source in &metadata {
        if source.encrypted {
            continue;
        }
        let path = vault.fs.id_to_path(&source.id);
        let Ok(note) = vault.fs.read_note(&path) else {
            continue;
        };
        for link in parse_wiki_links(&note.body) {
            let normalized = normalize_target(&link.target);
            if !seen.insert((source.id.clone(), normalized.clone())) {
                continue;
            }
            let target_id = resolve_target(&source.id, &link.target, &exact, &candidates);
            edges.push(NoteLinkEdge {
                source_id: source.id.clone(),
                target_id,
                target: link.target,
                display_text: link.display_text,
            });
        }
    }

    Ok(NoteLinkGraph { nodes, edges })
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn parses_obsidian_wiki_links() {
        assert_eq!(
            parse_wiki_links("a [[Note]] b [[Folder/Note|Alias]] c [[Note#Heading]]"),
            vec![
                ParsedWikiLink {
                    target: "Note".into(),
                    display_text: "Note".into()
                },
                ParsedWikiLink {
                    target: "Folder/Note".into(),
                    display_text: "Alias".into()
                },
                ParsedWikiLink {
                    target: "Note".into(),
                    display_text: "Note".into()
                },
            ]
        );
    }

    #[test]
    fn ignores_wiki_syntax_inside_code() {
        assert_eq!(
            parse_wiki_links("`[[Inline]]`\n\n```\n[[Fenced]]\n```\n\n[[Real]]"),
            vec![ParsedWikiLink {
                target: "Real".into(),
                display_text: "Real".into()
            }],
        );
    }

    #[test]
    fn resolves_same_folder_before_ambiguous_titles() {
        let exact = HashMap::from([
            ("a/source".into(), "a/source.md".into()),
            ("a/note".into(), "a/note.md".into()),
            ("b/note".into(), "b/note.md".into()),
        ]);
        let candidates =
            HashMap::from([("note".into(), vec!["a/note.md".into(), "b/note.md".into()])]);
        assert_eq!(
            resolve_target("a/source.md", "Note", &exact, &candidates),
            Some("a/note.md".into()),
        );
        assert_eq!(resolve_target("root.md", "Note", &exact, &candidates), None);
    }

    #[test]
    fn does_not_treat_filename_and_title_of_same_note_as_ambiguous() {
        let exact = HashMap::from([(
            "ai框架研究/langgraph-vs-crewai-深度对比分析".into(),
            "AI框架研究/LangGraph-vs-CrewAI-深度对比分析.md".into(),
        )]);
        let mut candidates = HashMap::new();
        add_candidate(
            &mut candidates,
            "langgraph-vs-crewai-深度对比分析".into(),
            "AI框架研究/LangGraph-vs-CrewAI-深度对比分析.md",
        );
        add_candidate(
            &mut candidates,
            "langgraph-vs-crewai-深度对比分析".into(),
            "AI框架研究/LangGraph-vs-CrewAI-深度对比分析.md",
        );

        assert_eq!(
            resolve_target(
                "AI研究前沿/source.md",
                "LangGraph-vs-CrewAI-深度对比分析",
                &exact,
                &candidates,
            ),
            Some("AI框架研究/LangGraph-vs-CrewAI-深度对比分析.md".into()),
        );
    }

    #[test]
    fn resolves_parent_relative_paths() {
        let exact = HashMap::from([(
            "ai框架研究/langgraph-vs-crewai-深度对比分析".into(),
            "AI框架研究/LangGraph-vs-CrewAI-深度对比分析.md".into(),
        )]);

        assert_eq!(
            resolve_target(
                "AI研究前沿/source.md",
                "../AI框架研究/LangGraph-vs-CrewAI-深度对比分析.md",
                &exact,
                &HashMap::new(),
            ),
            Some("AI框架研究/LangGraph-vs-CrewAI-深度对比分析.md".into()),
        );
    }
}
