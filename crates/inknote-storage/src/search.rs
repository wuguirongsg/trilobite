use std::collections::{HashMap, HashSet};
use std::path::Path;
use std::time::UNIX_EPOCH;

use anyhow::Result;
use tantivy::collector::TopDocs;
use tantivy::query::{BooleanQuery, Occur, QueryParser, RangeQuery, TermQuery};
use tantivy::schema::{
    Field, IndexRecordOption, Schema, TextFieldIndexing, TextOptions, Value, FAST, STORED, STRING,
};
use tantivy::tokenizer::NgramTokenizer;
use tantivy::{doc, Index, IndexWriter, ReloadPolicy, TantivyDocument, Term};

use inknote_core::Note;
use walkdir::{DirEntry, WalkDir};

/// CJK 友好的 tokenizer 名称（1-gram ~ 2-gram 字符切割）
const CN_TOKENIZER: &str = "cn_ngram";
const MAX_INDEXED_BYTES: u64 = 2 * 1024 * 1024;
const TEXT_EXTENSIONS: &[&str] = &[
    "md",
    "markdown",
    "txt",
    "json",
    "jsonc",
    "yaml",
    "yml",
    "toml",
    "xml",
    "html",
    "css",
    "scss",
    "ts",
    "tsx",
    "js",
    "jsx",
    "mjs",
    "cjs",
    "py",
    "rs",
    "go",
    "java",
    "kt",
    "swift",
    "c",
    "h",
    "cpp",
    "hpp",
    "cs",
    "rb",
    "php",
    "sh",
    "bash",
    "zsh",
    "fish",
    "sql",
    "graphql",
    "vue",
    "svelte",
    "astro",
    "ini",
    "cfg",
    "conf",
    "gitignore",
    "dockerignore",
    "editorconfig",
    "lock",
    "csv",
    "log",
    "r",
    "lua",
    "zig",
    "dart",
];
const IGNORED_DIRS: &[&str] = &[
    ".git",
    ".hg",
    ".svn",
    ".idea",
    ".vscode",
    ".trash",
    "node_modules",
    "target",
    "build",
    "dist",
    "coverage",
    "__pycache__",
    ".venv",
    "venv",
];

pub struct SearchIndex {
    index: Index,
    writer: IndexWriter,
    // schema fields
    f_id: Field,
    f_title: Field,
    f_body: Field,
    f_tags: Field,
    f_updated_at: Field,
    fingerprints: HashMap<String, (u64, i64)>,
}

#[derive(Debug, serde::Serialize, serde::Deserialize)]
pub struct SearchHit {
    pub id: String,
    pub title: String,
    pub tags: Vec<String>,
    pub updated_at: i64,
    /// 摘要片段（最多 200 字）
    pub snippet: String,
}

#[derive(Debug, Default)]
pub struct SearchQuery {
    pub text: Option<String>,
    pub tags: Vec<String>,
    pub date_from: Option<i64>,
    pub date_to: Option<i64>,
}

impl SearchIndex {
    /// 打开或新建位于 `index_dir` 的索引（schema 不兼容时自动清空重建）
    pub fn open_or_create(index_dir: &Path) -> Result<Self> {
        std::fs::create_dir_all(index_dir)?;
        match Self::build(index_dir) {
            Ok(idx) => return Ok(idx),
            Err(e) => {
                tracing::warn!("search index open failed ({e}), recreating");
                let _ = std::fs::remove_dir_all(index_dir);
                std::fs::create_dir_all(index_dir)?;
            }
        }
        Self::build(index_dir)
    }

    fn build(index_dir: &Path) -> Result<Self> {
        let mut schema_builder = Schema::builder();

        // id：可存储、可精确匹配（STRING = 不分词）
        let f_id = schema_builder.add_text_field("id", STRING | STORED);
        // title：cn_ngram tokenizer（支持中文字符级切割）+ 存储（用于展示）
        let title_options = TextOptions::default()
            .set_indexing_options(
                TextFieldIndexing::default()
                    .set_tokenizer(CN_TOKENIZER)
                    .set_index_option(IndexRecordOption::WithFreqsAndPositions),
            )
            .set_stored();
        let f_title = schema_builder.add_text_field("title", title_options);
        // body：cn_ngram tokenizer，仅索引，不存储（节省空间）
        let body_options = TextOptions::default().set_indexing_options(
            TextFieldIndexing::default()
                .set_tokenizer(CN_TOKENIZER)
                .set_index_option(IndexRecordOption::WithFreqsAndPositions),
        );
        let f_body = schema_builder.add_text_field("body", body_options);
        // tags：存储，精确匹配
        let f_tags = schema_builder.add_text_field("tags", STRING | STORED);
        // updated_at：i64 秒级时间戳，用于范围过滤
        let f_updated_at = schema_builder.add_i64_field("updated_at", STORED | FAST);

        let schema = schema_builder.build();

        let dir = tantivy::directory::MmapDirectory::open(index_dir)?;
        let index = Index::open_or_create(dir, schema)?;

        // 注册 CJK n-gram tokenizer（1~2字符），使"工业"能命中"工业设计"
        index
            .tokenizers()
            .register(CN_TOKENIZER, NgramTokenizer::new(1, 2, false)?);

        // 15 MB 写缓冲，足够增量写入
        let writer = index.writer(15_000_000)?;

        Ok(SearchIndex {
            index,
            writer,
            f_id,
            f_title,
            f_body,
            f_tags,
            f_updated_at,
            fingerprints: HashMap::new(),
        })
    }

    fn add_document(
        &mut self,
        id: &str,
        title: &str,
        body: &str,
        tags: &[String],
        updated_at: i64,
    ) -> Result<()> {
        self.writer
            .delete_term(Term::from_field_text(self.f_id, id));
        self.writer.add_document(doc!(
            self.f_id => id,
            self.f_title => title,
            self.f_body => body,
            self.f_tags => tags.join(" "),
            self.f_updated_at => updated_at,
        ))?;
        Ok(())
    }

    /// 索引或更新一篇笔记（先删后增，幂等）
    pub fn index_note(&mut self, note: &Note) -> Result<()> {
        // 若是加密笔记，只索引元数据，不索引正文
        let body_text = if note.front_matter.encrypted {
            String::new()
        } else {
            note.body.clone()
        };

        let updated_ts = note.updated_at.timestamp();
        self.add_document(
            &note.id,
            &note.front_matter.title,
            &body_text,
            &note.front_matter.tags,
            updated_ts,
        )?;
        self.writer.commit()?;
        Ok(())
    }

    /// Rebuild the lexical index from all safe UTF-8 text files in a workspace.
    pub fn rebuild_workspace(&mut self, root: &Path) -> Result<usize> {
        self.writer.delete_all_documents()?;
        self.fingerprints.clear();
        let mut count = 0;
        for entry in workspace_files(root) {
            if self.add_workspace_file(root, entry.path())? {
                count += 1;
            }
        }
        self.writer.commit()?;
        Ok(count)
    }

    /// Refresh changed/deleted files before a query. Metadata scanning is cheap;
    /// file contents are read only when size or mtime changed.
    pub fn sync_workspace(&mut self, root: &Path) -> Result<usize> {
        let mut seen = HashSet::new();
        let mut changed = 0;
        for entry in workspace_files(root) {
            let path = entry.path();
            let Some(id) = workspace_relative_id(root, path) else {
                continue;
            };
            seen.insert(id.clone());
            let fingerprint = file_fingerprint(path)?;
            if self.fingerprints.get(&id) != Some(&fingerprint)
                && self.add_workspace_file(root, path)?
            {
                changed += 1;
            }
        }
        let removed: Vec<String> = self
            .fingerprints
            .keys()
            .filter(|id| !seen.contains(*id))
            .cloned()
            .collect();
        for id in removed {
            self.writer
                .delete_term(Term::from_field_text(self.f_id, &id));
            self.fingerprints.remove(&id);
            changed += 1;
        }
        if changed > 0 {
            self.writer.commit()?;
        }
        Ok(changed)
    }

    /// Incrementally update one file written through the Host/UI path.
    pub fn index_workspace_file(&mut self, root: &Path, path: &Path) -> Result<bool> {
        let changed = self.add_workspace_file(root, path)?;
        if changed {
            self.writer.commit()?;
        }
        Ok(changed)
    }

    fn add_workspace_file(&mut self, root: &Path, path: &Path) -> Result<bool> {
        let Some(id) = workspace_relative_id(root, path) else {
            return Ok(false);
        };
        if !is_indexable_text_file(path) {
            let existed = self.fingerprints.remove(&id).is_some();
            self.writer
                .delete_term(Term::from_field_text(self.f_id, &id));
            return Ok(existed);
        }
        let fingerprint = file_fingerprint(path)?;
        if self.fingerprints.get(&id) == Some(&fingerprint) {
            return Ok(false);
        }
        let Ok(body) = std::fs::read_to_string(path) else {
            let existed = self.fingerprints.remove(&id).is_some();
            self.writer
                .delete_term(Term::from_field_text(self.f_id, &id));
            return Ok(existed);
        };
        let title = path
            .file_name()
            .and_then(|value| value.to_str())
            .unwrap_or(&id);
        self.add_document(&id, title, &body, &[], fingerprint.1)?;
        self.fingerprints.insert(id, fingerprint);
        Ok(true)
    }

    /// 从索引删除一篇笔记
    pub fn delete_note(&mut self, note_id: &str) -> Result<()> {
        let id_term = Term::from_field_text(self.f_id, note_id);
        self.writer.delete_term(id_term);
        self.writer.commit()?;
        Ok(())
    }

    /// 清空整个索引。用于启动时全量重建前剔除已不存在文件的残留文档
    /// （笔记 id 即路径，改名/移动会产生新 id，旧 id 文档否则永久残留导致搜索重复）。
    pub fn clear(&mut self) -> Result<()> {
        self.writer.delete_all_documents()?;
        self.fingerprints.clear();
        self.writer.commit()?;
        Ok(())
    }

    /// 全文搜索 + 可选标签过滤 + 可选日期范围，最多返回 `limit` 条
    pub fn search(&self, query: &SearchQuery, limit: usize) -> Result<Vec<SearchHit>> {
        let reader = self
            .index
            .reader_builder()
            .reload_policy(ReloadPolicy::Manual)
            .try_into()?;
        reader.reload()?;
        let searcher = reader.searcher();

        let mut sub_queries: Vec<(Occur, Box<dyn tantivy::query::Query>)> = Vec::new();

        // 全文查询
        if let Some(ref text) = query.text {
            if !text.trim().is_empty() {
                let qp = QueryParser::for_index(&self.index, vec![self.f_title, self.f_body]);
                let q = qp.parse_query(text)?;
                sub_queries.push((Occur::Must, q));
            }
        }

        // 标签精确过滤（多标签 AND）
        for tag in &query.tags {
            let term = Term::from_field_text(self.f_tags, tag);
            let tq: Box<dyn tantivy::query::Query> =
                Box::new(TermQuery::new(term, IndexRecordOption::Basic));
            sub_queries.push((Occur::Must, tq));
        }

        // 日期范围过滤
        if query.date_from.is_some() || query.date_to.is_some() {
            use std::ops::Bound;
            let lo = query
                .date_from
                .map(Bound::Included)
                .unwrap_or(Bound::Unbounded);
            let hi = query
                .date_to
                .map(Bound::Included)
                .unwrap_or(Bound::Unbounded);
            let rq: Box<dyn tantivy::query::Query> =
                Box::new(RangeQuery::new_i64_bounds("updated_at".to_string(), lo, hi));
            sub_queries.push((Occur::Must, rq));
        }

        if sub_queries.is_empty() {
            return Ok(Vec::new());
        }

        let final_query: Box<dyn tantivy::query::Query> = if sub_queries.len() == 1 {
            sub_queries.remove(0).1
        } else {
            Box::new(BooleanQuery::new(sub_queries))
        };

        let top_docs = searcher.search(&*final_query, &TopDocs::with_limit(limit))?;

        let mut hits = Vec::with_capacity(top_docs.len());
        for (_score, doc_addr) in top_docs {
            let doc: TantivyDocument = searcher.doc(doc_addr)?;

            let id = doc
                .get_first(self.f_id)
                .and_then(|v| v.as_str())
                .unwrap_or("")
                .to_string();
            let title = doc
                .get_first(self.f_title)
                .and_then(|v| v.as_str())
                .unwrap_or("")
                .to_string();
            let tags_raw = doc
                .get_first(self.f_tags)
                .and_then(|v| v.as_str())
                .unwrap_or("")
                .to_string();
            let tags: Vec<String> = if tags_raw.is_empty() {
                Vec::new()
            } else {
                tags_raw.split_whitespace().map(str::to_string).collect()
            };
            let updated_at = doc
                .get_first(self.f_updated_at)
                .and_then(|v| v.as_i64())
                .unwrap_or(0);

            // snippet 取 title 作为占位（body 未 stored，需调用方从 fs 读取片段）
            let snippet = title.chars().take(200).collect();

            hits.push(SearchHit {
                id,
                title,
                tags,
                updated_at,
                snippet,
            });
        }

        Ok(hits)
    }
}

fn workspace_files(root: &Path) -> impl Iterator<Item = DirEntry> {
    WalkDir::new(root)
        .follow_links(false)
        .into_iter()
        .filter_entry(|entry| {
            if entry.depth() == 0 || !entry.file_type().is_dir() {
                return true;
            }
            let name = entry.file_name().to_string_lossy();
            !name.starts_with('.') && !IGNORED_DIRS.contains(&name.as_ref())
        })
        .filter_map(Result::ok)
        .filter(|entry| entry.file_type().is_file() && is_indexable_text_file(entry.path()))
}

fn workspace_relative_id(root: &Path, path: &Path) -> Option<String> {
    path.strip_prefix(root)
        .ok()
        .map(|value| value.to_string_lossy().replace('\\', "/"))
}

fn file_fingerprint(path: &Path) -> Result<(u64, i64)> {
    let metadata = std::fs::metadata(path)?;
    let modified = metadata
        .modified()
        .ok()
        .and_then(|value| value.duration_since(UNIX_EPOCH).ok())
        .map(|value| i64::try_from(value.as_nanos()).unwrap_or(i64::MAX))
        .unwrap_or_default();
    Ok((metadata.len(), modified))
}

fn is_indexable_text_file(path: &Path) -> bool {
    let Ok(metadata) = std::fs::symlink_metadata(path) else {
        return false;
    };
    if metadata.file_type().is_symlink()
        || !metadata.is_file()
        || metadata.len() > MAX_INDEXED_BYTES
    {
        return false;
    }
    let name = path
        .file_name()
        .and_then(|value| value.to_str())
        .unwrap_or("");
    let lower = name.to_lowercase();
    if lower == ".env" || lower.starts_with(".env.") {
        return false;
    }
    let extension = if lower.starts_with('.') && !lower[1..].contains('.') {
        &lower[1..]
    } else {
        lower.rsplit_once('.').map(|(_, ext)| ext).unwrap_or("")
    };
    TEXT_EXTENSIONS.contains(&extension)
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::path::PathBuf;

    fn temp_workspace(name: &str) -> PathBuf {
        let path =
            std::env::temp_dir().join(format!("trilobite-search-{name}-{}", std::process::id()));
        let _ = std::fs::remove_dir_all(&path);
        std::fs::create_dir_all(&path).unwrap();
        path
    }

    #[test]
    fn workspace_index_covers_code_and_tracks_external_changes() {
        let root = temp_workspace("sync");
        std::fs::write(root.join("main.rs"), "fn trilobite_marker() {}").unwrap();
        std::fs::write(root.join("README.md"), "old content").unwrap();
        std::fs::write(root.join(".env"), "TRILOBITE_SECRET=hidden").unwrap();
        let index_dir = root.join("index");
        let mut index = SearchIndex::open_or_create(&index_dir).unwrap();
        index.rebuild_workspace(&root).unwrap();

        let query = SearchQuery {
            text: Some("trilobite_marker".into()),
            ..Default::default()
        };
        assert_eq!(index.search(&query, 10).unwrap()[0].id, "main.rs");

        std::fs::write(root.join("README.md"), "fresh signal").unwrap();
        index.sync_workspace(&root).unwrap();
        let fresh = SearchQuery {
            text: Some("fresh signal".into()),
            ..Default::default()
        };
        assert_eq!(index.search(&fresh, 10).unwrap()[0].id, "README.md");

        std::fs::write(root.join("README.md"), [0xff, 0xfe, 0xfd]).unwrap();
        index.sync_workspace(&root).unwrap();
        assert!(index.search(&fresh, 10).unwrap().is_empty());

        let secret = SearchQuery {
            text: Some("TRILOBITE_SECRET".into()),
            ..Default::default()
        };
        assert!(index.search(&secret, 10).unwrap().is_empty());
        std::fs::remove_dir_all(root).ok();
    }
}
