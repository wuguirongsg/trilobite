import { materialFileIcon, materialFolderIcon } from "../../lib/fileKindIcon";
import { materialIconUrl } from "../../lib/materialIconAssets";

export function FileKindIcon({
  name,
  folder,
  opened = false,
}: {
  name: string;
  folder?: boolean;
  opened?: boolean;
}) {
  const id = folder ? materialFolderIcon(name, opened) : materialFileIcon(name);
  return (
    <img
      src={materialIconUrl(id)}
      alt=""
      draggable={false}
      width={16}
      height={16}
      className="size-4 flex-shrink-0 object-contain select-none"
    />
  );
}
