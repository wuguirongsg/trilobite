/// Host / UI / sidecar 之间可版本化协议的当前版本。
///
/// 变更破坏性 schema 时递增，并在迁移期兼容读取旧版本。
pub const PROTOCOL_VERSION: u32 = 1;
