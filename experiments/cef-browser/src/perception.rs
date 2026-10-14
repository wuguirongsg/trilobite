//! Renderer-only fixed extraction/action programs. No page-callable extension
//! or arbitrary eval API: the host only ever picks one of three fixed scripts.
use cef::*;

pub const REQUEST: &str = trilobite_cef_c0::SNAPSHOT_REQUEST;
pub const RESULT: &str = trilobite_cef_c0::SNAPSHOT_RESULT;
pub const INVENTORY_REQUEST: &str = trilobite_cef_c0::INVENTORY_REQUEST;
pub const INVENTORY_RESULT: &str = trilobite_cef_c0::INVENTORY_RESULT;
pub const ACT_REQUEST: &str = trilobite_cef_c0::ACT_REQUEST;
pub const ACT_RESULT: &str = trilobite_cef_c0::ACT_RESULT;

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
                _=>return 0,
            };
            let mut value=None;let mut exception=None;
            let Some(context)=frame.v8_context() else{return 1};
            if context.enter()!=1{return 1}
            let ok=context.eval(Some(&CefString::from(program.as_str())),None,0,Some(&mut value),Some(&mut exception));
            context.exit();
            let result=if ok==1 {value.map(|v|CefString::from(&v.string_value()).to_string())} else {None};
            let Some(result)=result.filter(|s|s.len()<=64000) else{return 1};
            let Some(mut reply)=process_message_create(Some(&CefString::from(reply_name))) else{return 1};
            if let Some(list)=reply.argument_list(){
                list.set_string(0,Some(&CefString::from(id.as_str())));
                list.set_string(1,Some(&CefString::from(result.as_str())));
            }
            frame.send_process_message(ProcessId::BROWSER,Some(&mut reply));1
        }
    }
}
