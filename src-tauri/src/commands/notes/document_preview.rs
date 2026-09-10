use trilobite_capability::preview_document as preview_document_core;
pub use trilobite_capability::DocumentPreview;

/// 读取本地材料文件，供编辑器参考面板做只读文本/Markdown 预览。
#[tauri::command]
pub fn preview_document(file_path: String) -> Result<DocumentPreview, String> {
    preview_document_core(file_path)
}
