import {
  FormattingToolbar,
  BlockTypeSelect,
  BasicTextStyleButton,
  ColorStyleButton,
  TextAlignButton,
  CreateLinkButton,
  NestBlockButton,
  UnnestBlockButton,
  useBlockNoteEditor,
  useComponentsContext,
} from "@blocknote/react";
import { MessageSquare } from "lucide-react";
import { useUiStore } from "../../stores/uiStore";

export function InkNoteFormattingToolbar() {
  const editor = useBlockNoteEditor();
  const Components = useComponentsContext()!;

  const handleAskAgent = () => {
    const selectedText = editor.getSelectedText();
    if (!selectedText) return;
    const text = selectedText.trim();
    if (!text) return;
    const prompt = `我选中了当前笔记中的这段文字：\n\n"${text}"\n\n请帮我分析、润色或解释这段内容。`;
    const { openAgentPanel } = useUiStore.getState();
    openAgentPanel();
    window.dispatchEvent(new CustomEvent("inknote:agent-draft", { detail: { text: prompt } }));
    setTimeout(() => {
      window.dispatchEvent(new CustomEvent("inknote:agent-draft", { detail: { text: prompt } }));
    }, 0);
  };

  return (
    <FormattingToolbar>
      <BlockTypeSelect key={"blockTypeSelect"} />

      <BasicTextStyleButton basicTextStyle={"bold"} key={"boldStyleButton"} />
      <BasicTextStyleButton basicTextStyle={"italic"} key={"italicStyleButton"} />
      <BasicTextStyleButton basicTextStyle={"underline"} key={"underlineStyleButton"} />
      <BasicTextStyleButton basicTextStyle={"strike"} key={"strikeStyleButton"} />
      <BasicTextStyleButton basicTextStyle={"code"} key={"codeStyleButton"} />

      <ColorStyleButton key={"colorStyleButton"} />

      <TextAlignButton textAlignment={"left"} key={"textAlignLeftButton"} />
      <TextAlignButton textAlignment={"center"} key={"textAlignCenterButton"} />
      <TextAlignButton textAlignment={"right"} key={"textAlignRightButton"} />

      <CreateLinkButton key={"createLinkButton"} />

      <NestBlockButton key={"nestBlockButton"} />
      <UnnestBlockButton key={"unnestBlockButton"} />

      <div className="w-px h-4 bg-outline-variant/30 self-center mx-1 shrink-0" />

      <Components.FormattingToolbar.Button
        label="问 Agent"
        mainTooltip="问 Agent"
        onClick={handleAskAgent}
        icon={<MessageSquare size={16} />}
      />
    </FormattingToolbar>
  );
}
