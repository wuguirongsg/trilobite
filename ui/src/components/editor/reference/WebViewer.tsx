interface Props {
  url: string;
}

export function WebViewer({ url }: Props) {
  return (
    <iframe
      key={url}
      src={url}
      title="HTML 预览"
      className="block h-full w-full min-h-[520px] border-0 bg-background"
      referrerPolicy="no-referrer-when-downgrade"
    />
  );
}
