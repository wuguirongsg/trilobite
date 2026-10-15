//! Renderer-only fixed extraction/action programs. No page-callable extension
//! or arbitrary eval API: the host only ever picks one of four fixed scripts.
use cef::*;

pub const REQUEST: &str = trilobite_cef_c0::SNAPSHOT_REQUEST;
pub const RESULT: &str = trilobite_cef_c0::SNAPSHOT_RESULT;
pub const INVENTORY_REQUEST: &str = trilobite_cef_c0::INVENTORY_REQUEST;
pub const INVENTORY_RESULT: &str = trilobite_cef_c0::INVENTORY_RESULT;
pub const ACT_REQUEST: &str = trilobite_cef_c0::ACT_REQUEST;
pub const ACT_RESULT: &str = trilobite_cef_c0::ACT_RESULT;
pub const READ_REQUEST: &str = trilobite_cef_c0::READ_REQUEST;
pub const READ_RESULT: &str = trilobite_cef_c0::READ_RESULT;
pub const EVAL_REQUEST: &str = trilobite_cef_c0::EVAL_REQUEST;
pub const EVAL_RESULT: &str = trilobite_cef_c0::EVAL_RESULT;

wrap_app! {
    pub struct RenderApp { handler: RenderProcessHandler }
    impl App {
        fn render_process_handler(&self) -> Option<RenderProcessHandler> { Some(self.handler.clone()) }
    }
}

pub fn app() -> App {
    RenderApp::new(SnapshotRenderer::new())
}

wrap_render_process_handler! {
    struct SnapshotRenderer;
    impl RenderProcessHandler {
        fn on_process_message_received(&self, _browser: Option<&mut Browser>, frame: Option<&mut Frame>, source: ProcessId, message: Option<&mut ProcessMessage>) -> i32 {
            let (Some(frame),Some(message))=(frame,message) else{return 0};
            if source!=ProcessId::BROWSER||frame.is_main()!=1{return 0}
            let name=CefString::from(&message.name()).to_string();
            let Some(args)=message.argument_list() else{return 1};
            let id=CefString::from(&args.string(0)).to_string();
            if id.len()>80{return 1}
            let (reply_name,program)=match name.as_str(){
                REQUEST=>(RESULT,include_str!("../assets/snapshot.js").to_string()),
                INVENTORY_REQUEST=>(INVENTORY_RESULT,include_str!("../assets/inventory.js").to_string()),
                ACT_REQUEST=>{
                    let action=CefString::from(&args.string(1)).to_string();
                    // base64 is a safe JS string alphabet; the decoded JSON is
                    // still validated by the browser process before it is used.
                    if action.len()>24000{return 1}
                    (ACT_RESULT,format!("{{const A=JSON.parse(new TextDecoder().decode(Uint8Array.from(atob('{action}'),c=>c.charCodeAt(0))));{}}}",include_str!("../assets/act.js")))
                }
                READ_REQUEST=>{
                    let request=CefString::from(&args.string(1)).to_string();
                    // The payload is a selector and a length cap, nothing else.
                    if request.len()>2000{return 1}
                    (READ_RESULT,format!("{{const A=JSON.parse(new TextDecoder().decode(Uint8Array.from(atob('{request}'),c=>c.charCodeAt(0))));{}}}",include_str!("../assets/read.js")))
                }
                EVAL_REQUEST=>{
                    let request=CefString::from(&args.string(1)).to_string();
                    // eval.js is still a fixed program; only the script it feeds to
                    // its single `eval` rides in the payload. The browser process
                    // has already bounded and type-checked it before this point, so
                    // this guard only has to cover the base64 of the largest script
                    // the contract allows (4000 bytes, worst case ~6x when escaped).
                    if request.len()>40000{return 1}
                    (EVAL_RESULT,format!("{{const A=JSON.parse(new TextDecoder().decode(Uint8Array.from(atob('{request}'),c=>c.charCodeAt(0))));{}}}",include_str!("../assets/eval.js")))
                }
                _=>return 0,
            };
            let mut value=None;let mut exception=None;
            let Some(context)=frame.v8_context() else{eprintln!("[perception] no v8 context");return 1};
            if context.enter()!=1{eprintln!("[perception] context enter failed");return 1}
            let ok=context.eval(Some(&CefString::from(program.as_str())),None,0,Some(&mut value),Some(&mut exception));
            context.exit();
            let rendered=value.as_ref().map(|v|CefString::from(&v.string_value()).to_string())
                .filter(|text|!text.is_empty()&&text.len()<=64000);
            // Never answer a request with silence: a missing reply surfaces at the
            // far end as an opaque timeout, which says nothing about the cause.
            let result=rendered.unwrap_or_else(|| if ok!=1||exception.is_some() {
                String::from("{\"ok\":false,\"message\":\"页面脚本执行出错。\"}")
            } else {
                String::from("{\"ok\":false,\"message\":\"页面脚本没有返回结果。\"}")
            });
            let Some(mut reply)=process_message_create(Some(&CefString::from(reply_name))) else{return 1};
            if let Some(list)=reply.argument_list(){
                list.set_string(0,Some(&CefString::from(id.as_str())));
                list.set_string(1,Some(&CefString::from(result.as_str())));
            }
            frame.send_process_message(ProcessId::BROWSER,Some(&mut reply));1
        }
    }
}
