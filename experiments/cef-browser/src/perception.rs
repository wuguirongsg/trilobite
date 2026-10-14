//! Renderer-only fixed extraction. No page-callable extension or arbitrary eval API.
use cef::*;

pub const REQUEST: &str = "tlb.page.snapshot.v1";
pub const RESULT: &str = "tlb.page.snapshot.result.v1";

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
            if source!=ProcessId::BROWSER||frame.is_main()!=1||CefString::from(&message.name()).to_string()!=REQUEST{return 0}
            let Some(args)=message.argument_list() else{return 1};
            let id=CefString::from(&args.string(0)).to_string();
            if id.len()>80{return 1}
            let mut value=None;let mut exception=None;
            let Some(context)=frame.v8_context() else{return 1};
            if context.enter()!=1{return 1}
            let ok=context.eval(Some(&CefString::from(include_str!("../assets/snapshot.js"))),None,0,Some(&mut value),Some(&mut exception));
            context.exit();
            let result=if ok==1 {value.map(|v|CefString::from(&v.string_value()).to_string())} else {None};
            let Some(result)=result.filter(|s|s.len()<=64000) else{return 1};
            let Some(mut reply)=process_message_create(Some(&CefString::from(RESULT))) else{return 1};
            if let Some(list)=reply.argument_list(){
                list.set_string(0,Some(&CefString::from(id.as_str())));
                list.set_string(1,Some(&CefString::from(result.as_str())));
            }
            frame.send_process_message(ProcessId::BROWSER,Some(&mut reply));1
        }
    }
}
