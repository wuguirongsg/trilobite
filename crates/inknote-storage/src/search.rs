use std::path::Path;

use anyhow::Result;
use tantivy::collector::TopDocs;
use tantivy::query::{BooleanQuery, Occur, QueryParser, RangeQuery, TermQuery};
use tantivy::schema::{
    Field, IndexRecordOption, Schema, TextFieldIndexing, TextOptions, Value, FAST, STORED, STRING,
};
use tantivy::tokenizer::NgramTokenizer;
use tantivy::{doc, Index, IndexWriter, ReloadPolicy, TantivyDocument, Term};

use inknote_core::Note;

/// CJK 友好的 tokenizer 名称（1-gram ~ 2-gram 字符切割）
const CN_TOKENIZER: &str = "cn_ngram";

pub struct SearchIndex {
    index: Index,
    writer: IndexWriter,
    // schema fields
    f_id: Field,
    f_title: Field,
    f_body: Field,
    f_tags: Field,
    f_updated_at: Field,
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
        index.tokenizers().register(
            CN_TOKENIZER,
            NgramTokenizer::new(1, 2, false)?,
        );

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
        })
    }

    /// 索引或更新一篇笔记（先删后增，幂等）
    pub fn index_note(&mut self, note: &Note) -> Result<()> {
        // 删除旧文档（若存在）
        let id_term = Term::from_field_text(self.f_id, &note.id);
        self.writer.delete_term(id_term);

        // 若是加密笔记，只索引元数据，不索引正文
        let body_text = if note.front_matter.encrypted {
            String::new()
        } else {
            note.body.clone()
        };

        let tags_joined = note.front_matter.tags.join(" ");
        let updated_ts = note.updated_at.timestamp();

        self.writer.add_document(doc!(
            self.f_id => note.id.as_str(),
            self.f_title => note.front_matter.title.as_str(),
            self.f_body => body_text.as_str(),
            self.f_tags => tags_joined.as_str(),
            self.f_updated_at => updated_ts,
        ))?;

        self.writer.commit()?;
        Ok(())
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
