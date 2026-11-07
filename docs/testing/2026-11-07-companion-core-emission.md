# 机器人内胆自发光（2026-11-07）

状态：implemented；原生最终观感待确认。features.json不变。

## 开发记录

版本0.4.51 → 0.4.52，版本脚本递增和检查通过。

- 仅给原MeshStandardMaterial内胆添加emissive=#12b9d0、emissiveIntensity=0.65，基色#078e9e/roughness0.3保留。内胆持续柔亮，保留几何明暗。
- 自发光通过现有水晶透射显示，不增加点光源、额外绘制、后期Bloom或逐帧更新；不是向桌面/空气投射光线的体积光。无色水晶壳/连续圆弧前框、0.84内胆、屏幕眼睛及睡眠专属粉色灯带不改。

## 验证

- 独立Vite31510/Chromium真实React/WebGL和Tauri mock，比较同场景发光开/关，检查正面/侧面、浅深底及118×102。
- 额外只在浏览器测试场景中关闭直接光和environmentIntensity，内胆仍显示青蓝自发光，确认非单纯反射外部光线；生产照明未改。
- 最终实际场景读取coreEmission=12b9d0/intensity=0.65，清醒表情时rimOpacity=0；睡眠截图仍按原规则亮粉灯。未操作真实自主状态、用户库或启停用户已有应用。
- TypeScript、设计检测和git diff --check通过；纯材质参数变更不新增镜像单测。
- 最终0.4.52生产构建通过（6632模块，Vite阶段约104秒），含版本一致性和TypeScript检查；既有分包/依赖提示保持。
