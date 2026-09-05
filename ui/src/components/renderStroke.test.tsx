import { describe, it, expect } from "vitest";
import { renderToStaticMarkup } from "react-dom/server";
import type { ReactElement } from "react";
import type { AnnotationStroke } from "../types";
import { renderStroke } from "./annotation/renderStroke";

function makeStroke(partial: Partial<AnnotationStroke>): AnnotationStroke {
  return {
    id: "s1",
    tool: "pen",
    color: "#1f2937",
    width: 4,
    opacity: 0.8,
    points: [
      { x: 10, y: 10, t: 0 },
      { x: 40, y: 30, t: 1 },
    ],
    ...partial,
  };
}

function svg(stroke: AnnotationStroke): string {
  const el = renderStroke(stroke);
  if (el === null) return "null";
  return renderToStaticMarkup(el as ReactElement);
}

describe("renderStroke", () => {
  it("无点返回 null", () => {
    expect(renderStroke(makeStroke({ points: [] }))).toBeNull();
  });

  it("pen", () => {
    expect(svg(makeStroke({ tool: "pen" }))).toMatchInlineSnapshot(`"<path d="M 10.991756514379013 8.51236522843148 Q 10.991756514379013 8.51236522843148 13.755342797742243 9.729485803386638 16.518929081105473 10.946606378341793 19.835429081105474 13.157606378341793 23.15192908110547 15.368606378341793 26.75453908110547 17.770346378341795 30.357149081105472 20.172086378341795 35.96303908110547 23.909346378341795 41.56892908110547 27.64660637834179 41.903594886574076 27.958695030168123 42.23826069204268 28.27078368199446 42.45575325486112 28.67339703630277 42.67324581767957 29.07601039061108 42.750793609108314 29.526994722925686 42.828341400537056 29.977979055240294 42.75782514634287 30.430116186919552 42.687308892148685 30.88225331859881 42.47611166276019 31.288204372603293 42.2649144333717 31.694155426607775 41.935148634456525 32.011417220422544 41.60538283554135 32.32867901423731 41.19157503329563 32.52403415430097 40.77776723104991 32.71938929436463 40.32324321160342 32.77238404594378 39.86871919215693 32.82537879752292 39.42106774032841 32.73046459613796 38.97341628849989 32.635550394753 38.57950662946429 32.40266478234385 38.1855969704287 32.16977916993469 37.8866715494691 31.823305331596423 37.5877461285095 31.476831493258153 37.415102516109016 31.05304533132499 37.24245890370854 30.62925916939183 37.21417293165899 30.172531206886863 37.18588695960945 29.715803244381895 37.304920176651194 29.273953019543868 37.42395339369295 28.832102794705836 37.677842990580004 28.451392142712415 37.93173258746706 28.070681490718993 38.293896256385 27.790970917331748 38.656059925302934 27.5112603439445 39.088579034514126 27.36183562003349 39.521098143725325 27.212410896122478 39.978687828321405 27.20891682972549 40.436277512917485 27.205422763328496 40.871028012129294 27.348225184119627 41.3057785113411 27.491027604910762 41.67217133313818 27.76517506173701 42.03856415493526 28.03932251856326 42.29823787415714 28.41611170032702 42.55791159337902 28.792900882090777 42.683678303075965 29.232881861998692 42.80944501277291 29.672862841906607 42.788136905240464 30.129969495218624 42.76682879770802 30.58707614853064 42.60067683742963 31.013449287980553 42.43452487715124 31.439822427430464 42.140925218227906 31.790820672766287 41.847325559304565 32.14181891810211 41.457018163528346 32.38069266038264 41.06671076775212 32.619566402663175 40.62056092249192 32.72130549801511 40.174411077231724 32.823044593367044 39.719130789058426 32.776996931650515 39.26385050088512 32.73094926993398 38.84710773615278 32.541936053486104 38.43036497142043 32.35292283703823 38.43071794515748 32.35315822934822 38.43107091889453 32.353393621658206 32.825180918894524 28.616133621658207 27.219290918894526 24.878873621658208 23.616680918894524 22.477133621658208 20.014070918894525 20.075393621658208 16.697570918894527 17.86439362165821 13.381070918894526 15.653393621658209 11.194657202257757 13.570514196613363 9.008243485620987 11.48763477156852 8.844641012231154 11.34734428273482 8.68103853884132 11.20705379390112 8.555765116498325 11.031686293460062 8.430491694155332 10.856318793019007 8.350828220051701 10.656066648335836 8.27116474594807 10.455814503652665 8.241741264941675 10.24231637878517 8.21231778393528 10.028818253917676 8.234844390124671 9.814482669914323 8.257370996314062 9.600147085910972 8.330538442289104 9.397431236984552 8.403705888264145 9.194715388058132 8.523261678627009 9.01540112887281 8.642817468989872 8.836086869687488 8.801813015587364 8.69059595341216 8.960808562184855 8.545105037136832 9.150003036378354 8.44189340266128 9.339197510571855 8.33868176818573 9.547594920631973 8.283748080555052 9.755992330692091 8.228814392924374 9.971480609354622 8.225351400644715 10.186968888017153 8.221888408365055 10.39702384640156 8.270097380710414 10.607078804785964 8.318306353055773 10.799492038841551 8.415385382288349 10.991905272897139 8.512464411520927 10.991830893638076 8.512414819976204 Z" fill="#1f2937" fill-opacity="0.8"></path>"`);
  });

  it("line solid", () => {
    expect(svg(makeStroke({ tool: "line", lineStyle: "solid" }))).toMatchInlineSnapshot(`"<line x1="10" y1="10" x2="40" y2="30" stroke="#1f2937" stroke-width="4" stroke-opacity="0.8" stroke-linecap="round"></line>"`);
  });

  it("line dashed", () => {
    expect(svg(makeStroke({ tool: "line", lineStyle: "dashed" }))).toMatchInlineSnapshot(`"<line x1="10" y1="10" x2="40" y2="30" stroke="#1f2937" stroke-width="4" stroke-opacity="0.8" stroke-linecap="round" stroke-dasharray="8.0 6.0"></line>"`);
  });

  it("line wavy", () => {
    expect(svg(makeStroke({ tool: "line", lineStyle: "wavy" }))).toMatchInlineSnapshot(`"<path d="M 10.0 10.0 L 11.8 15.5 L 16.9 15.9 L 23.0 14.8 L 26.2 18.3 L 27.3 24.6 L 30.9 27.4 L 37.2 26.1 L 41.9 27.2" fill="none" stroke="#1f2937" stroke-width="4" stroke-opacity="0.8" stroke-linecap="round" stroke-linejoin="round"></path>"`);
  });

  it("arrow solid", () => {
    expect(svg(makeStroke({ tool: "arrow", lineStyle: "solid" }))).toMatchInlineSnapshot(`"<g opacity="0.8"><line x1="10" y1="10" x2="25.023094701918815" y2="20.015396467945877" stroke="#1f2937" stroke-width="4" stroke-linecap="round"></line><path d="M 40 30 L 20.041464195289866 28.71281371507321 L 31.135468119794446 12.071807828316338 Z" fill="#1f2937" stroke="#1f2937" stroke-width="2" stroke-linejoin="round"></path></g>"`);
  });

  it("arrow wavy", () => {
    expect(svg(makeStroke({ tool: "arrow", lineStyle: "wavy" }))).toMatchInlineSnapshot(`"<g opacity="0.8"><path d="M 10.0 10.0 L 11.8 15.5 L 16.9 15.9 L 23.0 14.8 L 26.2 18.3 L 27.3 24.6 L 30.9 27.4 L 37.2 26.1 L 41.9 27.2" fill="none" stroke="#1f2937" stroke-width="4" stroke-linecap="round" stroke-linejoin="round"></path><path d="M 40 30 L 20.041464195289866 28.71281371507321 L 31.135468119794446 12.071807828316338 Z" fill="#1f2937" stroke="#1f2937" stroke-width="2" stroke-linejoin="round"></path></g>"`);
  });

  it("rectangle solid", () => {
    expect(svg(makeStroke({ tool: "rectangle", lineStyle: "solid" }))).toMatchInlineSnapshot(`"<g><rect x="10" y="10" width="30" height="20" fill="none" stroke="#1f2937" stroke-width="4" stroke-opacity="0.8" rx="8" ry="8"></rect></g>"`);
  });

  it("rectangle wavy", () => {
    expect(svg(makeStroke({ tool: "rectangle", lineStyle: "wavy" }))).toMatchInlineSnapshot(`"<g><rect x="10" y="10" width="30" height="20" fill="none" stroke="#1f2937" stroke-width="4" stroke-opacity="0.8" rx="8" ry="8"></rect></g>"`);
  });

  it("ellipse solid", () => {
    expect(svg(makeStroke({ tool: "ellipse", lineStyle: "solid" }))).toMatchInlineSnapshot(`"<g><ellipse cx="25" cy="20" rx="15" ry="10" fill="none" stroke="#1f2937" stroke-width="4" stroke-opacity="0.8"></ellipse></g>"`);
  });

  it("ellipse wavy", () => {
    expect(svg(makeStroke({ tool: "ellipse", lineStyle: "wavy" }))).toMatchInlineSnapshot(`"<g><ellipse cx="25" cy="20" rx="15" ry="10" fill="none" stroke="#1f2937" stroke-width="4" stroke-opacity="0.8"></ellipse></g>"`);
  });

  it("text", () => {
    expect(svg(makeStroke({ tool: "text", text: "你好", width: 5 }))).toMatchInlineSnapshot(`"<text x="10" y="10" fill="#1f2937" fill-opacity="0.8" font-size="25" font-family="&#x27;Ma Shan Zheng&#x27;, &#x27;HanziPen SC&#x27;, &#x27;翩翩体-简&#x27;, &#x27;翩翩体-繁&#x27;, &#x27;Hannotate SC&#x27;, &#x27;手札体-简&#x27;, &#x27;手札体-繁&#x27;, &#x27;Xingkai SC&#x27;, &#x27;行楷-简&#x27;, &#x27;行楷-繁&#x27;, &#x27;Wawati SC&#x27;, &#x27;娃娃体-简&#x27;, &#x27;娃娃体-繁&#x27;, &#x27;Weibei SC&#x27;, &#x27;魏碑-简&#x27;, &#x27;魏碑-繁&#x27;, &#x27;Libian SC&#x27;, &#x27;隶变-简&#x27;, &#x27;隶变-繁&#x27;, &#x27;Baoli SC&#x27;, &#x27;报隶-简&#x27;, &#x27;Yuanti SC&#x27;, &#x27;Kaiti SC&#x27;, &#x27;STXingkai&#x27;, &#x27;STKaiti&#x27;, &#x27;STXing&#x27;, &#x27;KaiTi&#x27;, &#x27;楷体&#x27;, &#x27;FZShuTi&#x27;, &#x27;FZYaoTi&#x27;, &#x27;华文行楷&#x27;, &#x27;华文楷体&#x27;, &#x27;方正舒体&#x27;, &#x27;方正姚体&#x27;, &#x27;YouYuan&#x27;, &#x27;幼圆&#x27;, &#x27;Bradley Hand&#x27;, &#x27;Comic Sans MS&#x27;, cursive">你好</text>"`);
  });

  it("plaintext", () => {
    expect(svg(makeStroke({ tool: "plaintext", text: "标签" }))).toMatchInlineSnapshot(`"<text x="10" y="10" fill="#1f2937" fill-opacity="0.8" font-size="20" font-family="&#x27;Ma Shan Zheng&#x27;, &#x27;HanziPen SC&#x27;, &#x27;翩翩体-简&#x27;, &#x27;翩翩体-繁&#x27;, &#x27;Hannotate SC&#x27;, &#x27;手札体-简&#x27;, &#x27;手札体-繁&#x27;, &#x27;Xingkai SC&#x27;, &#x27;行楷-简&#x27;, &#x27;行楷-繁&#x27;, &#x27;Wawati SC&#x27;, &#x27;娃娃体-简&#x27;, &#x27;娃娃体-繁&#x27;, &#x27;Weibei SC&#x27;, &#x27;魏碑-简&#x27;, &#x27;魏碑-繁&#x27;, &#x27;Libian SC&#x27;, &#x27;隶变-简&#x27;, &#x27;隶变-繁&#x27;, &#x27;Baoli SC&#x27;, &#x27;报隶-简&#x27;, &#x27;Yuanti SC&#x27;, &#x27;Kaiti SC&#x27;, &#x27;STXingkai&#x27;, &#x27;STKaiti&#x27;, &#x27;STXing&#x27;, &#x27;KaiTi&#x27;, &#x27;楷体&#x27;, &#x27;FZShuTi&#x27;, &#x27;FZYaoTi&#x27;, &#x27;华文行楷&#x27;, &#x27;华文楷体&#x27;, &#x27;方正舒体&#x27;, &#x27;方正姚体&#x27;, &#x27;YouYuan&#x27;, &#x27;幼圆&#x27;, &#x27;Bradley Hand&#x27;, &#x27;Comic Sans MS&#x27;, cursive">标签</text>"`);
  });
});
