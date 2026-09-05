import {
  DeleteLinkButton,
  EditLinkButton,
  LinkToolbar,
  type LinkToolbarProps,
} from "@blocknote/react";
import { ExternalLink } from "lucide-react";
import { routeAppLink } from "../../lib/noteLinkRouting";
import { useNoteStore } from "../../stores/noteStore";
import { useUiStore } from "../../stores/uiStore";

export function InkNoteLinkToolbar(props: LinkToolbarProps) {
  const openLink = (event: React.MouseEvent<HTMLButtonElement>) => {
    event.preventDefault();
    event.stopPropagation();

    const { notes, openNote } = useNoteStore.getState();
    const { setView } = useUiStore.getState();
    routeAppLink({ href: props.url, notes, openNote, setView });
    props.setToolbarOpen?.(false);
  };

  return (
    <LinkToolbar {...props}>
      <EditLinkButton
        url={props.url}
        text={props.text}
        range={props.range}
        setToolbarOpen={props.setToolbarOpen}
        setToolbarPositionFrozen={props.setToolbarPositionFrozen}
      />
      <button
        type="button"
        className="bn-button"
        aria-label="打开链接"
        title="打开链接"
        onMouseDown={(event) => event.preventDefault()}
        onClick={openLink}
      >
        <ExternalLink size={15} />
      </button>
      <DeleteLinkButton
        range={props.range}
        setToolbarOpen={props.setToolbarOpen}
      />
    </LinkToolbar>
  );
}
