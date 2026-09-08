interface WebViewerProps {
  url: string;
}

export function WebViewer({ url }: WebViewerProps) {
  return (
    <iframe
      key={url}
      src={url}
      title="HTML 预览"
      className="block h-full min-h-[520px] w-full border-0 bg-background"
      referrerPolicy="no-referrer-when-downgrade"
    />
  );
}
