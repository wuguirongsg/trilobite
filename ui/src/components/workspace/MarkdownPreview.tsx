import { convertFileSrc } from "@tauri-apps/api/core";
import { open } from "@tauri-apps/plugin-shell";
import {
  Children,
  type ComponentPropsWithoutRef,
  isValidElement,
  type ReactNode,
  useEffect,
  useMemo,
  useState,
} from "react";
import ReactMarkdown, { type Components, type ExtraProps } from "react-markdown";
import rehypeRaw from "rehype-raw";
import rehypeSanitize from "rehype-sanitize";
import remarkGfm from "remark-gfm";
import { ChatD2 } from "../agent/ChatD2";
import { ChatMermaid } from "../agent/ChatMermaid";
import { MarkdownMathCode } from "../agent/MarkdownMath";
import { remarkChatMath } from "../agent/remarkChatMath";
import { isExternalHttpLink } from "../../lib/fileLinkRouting";
import { resolveWorkspaceMarkdownPath } from "../../lib/fileKind";
import { markdownSanitizeSchema } from "../../lib/markdownSanitize";
import { api } from "../../lib/tauri";
import { useFileStore } from "../../stores/fileStore";

type MarkdownImageProps = ComponentPropsWithoutRef<"img"> & ExtraProps & {
  markdownPath: string;
};

function WorkspaceMarkdownImage({
  node: _node,
  markdownPath,
  src,
  alt,
  ...props
}: MarkdownImageProps) {
  const projectId = useFileStore((s) => s.projectId);
  const [resolvedSrc, setResolvedSrc] = useState<string | null>(null);

  useEffect(() => {
    if (!src) {
      setResolvedSrc(null);
      return;
    }
    if (/^https?:/i.test(src)) {
      setResolvedSrc(src);
      return;
    }

    const workspacePath = resolveWorkspaceMarkdownPath(markdownPath, src);
    if (!workspacePath) {
      setResolvedSrc(null);
      return;
    }

    let active = true;
    void api
      .resolveWorkspacePath(workspacePath, projectId)
      .then((absolutePath) => {
        if (active) setResolvedSrc(convertFileSrc(absolutePath));
      })
      .catch(() => {
        if (active) setResolvedSrc(null);
      });
    return () => {
      active = false;
    };
  }, [markdownPath, projectId, src]);

  if (!resolvedSrc) {
    return alt ? <span className="workspace-markdown-image-missing">{alt}</span> : null;
  }
  return <img {...props} src={resolvedSrc} alt={alt ?? ""} loading="lazy" />;
}

type MarkdownLinkProps = ComponentPropsWithoutRef<"a"> & ExtraProps & {
  markdownPath: string;
  openFile: (path: string) => Promise<boolean>;
};

function WorkspaceMarkdownLink({
  node: _node,
  markdownPath,
  openFile,
  href,
  onClick,
  ...props
}: MarkdownLinkProps) {
  const handleClick: NonNullable<ComponentPropsWithoutRef<"a">["onClick"]> = (event) => {
    onClick?.(event);
    if (event.defaultPrevented || !href || href.startsWith("#")) return;

    if (isExternalHttpLink(href)) {
      event.preventDefault();
      void open(href).catch(console.error);
      return;
    }

    const workspacePath = resolveWorkspaceMarkdownPath(markdownPath, href);
    if (!workspacePath) {
      event.preventDefault();
      return;
    }
    event.preventDefault();
    void openFile(workspacePath);
  };

  return <a {...props} href={href} onClick={handleClick} />;
}

type MarkdownPreProps = ComponentPropsWithoutRef<"pre"> & ExtraProps;

/** Replaces fenced ```mermaid / ```d2 blocks while leaving ordinary code blocks intact. */
function WorkspaceMarkdownPre({ node: _node, children, ...props }: MarkdownPreProps) {
  const [codeBlock] = Children.toArray(children);
  if (isValidElement<{ className?: string; children?: ReactNode }>(codeBlock)) {
    const className = codeBlock.props.className ?? "";
    const languages = className.split(" ");
    if (languages.includes("language-mermaid") || languages.includes("language-d2")) {
      const code = typeof codeBlock.props.children === "string" ? codeBlock.props.children : "";
      return languages.includes("language-d2") ? (
        <ChatD2 code={code.trim()} />
      ) : (
        <ChatMermaid code={code.trim()} />
      );
    }
  }
  return <pre {...props}>{children}</pre>;
}

interface MarkdownPreviewProps {
  content: string;
  relativePath: string;
}

/** Safe, GFM-capable renderer for workspace Markdown files. */
export function MarkdownPreview({ content, relativePath }: MarkdownPreviewProps) {
  const openFile = useFileStore((s) => s.openFile);
  const components = useMemo<Components>(
    () => ({
      a: (props) => (
        <WorkspaceMarkdownLink {...props} markdownPath={relativePath} openFile={openFile} />
      ),
      img: (props) => <WorkspaceMarkdownImage {...props} markdownPath={relativePath} />,
      code: MarkdownMathCode,
      pre: WorkspaceMarkdownPre,
    }),
    [openFile, relativePath],
  );

  return (
    <div className="workspace-markdown history-rendered h-full overflow-auto px-8 py-6">
      <ReactMarkdown
        remarkPlugins={[remarkGfm, remarkChatMath]}
        rehypePlugins={[rehypeRaw, [rehypeSanitize, markdownSanitizeSchema]]}
        components={components}
      >
        {content}
      </ReactMarkdown>
    </div>
  );
}
