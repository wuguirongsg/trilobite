/**
 * 界面目标导航：把「哪个项目、哪个标签、哪个 Gallery 分区」一次说清并执行。
 *
 * 为什么和 open_view 分开：open_view 只切顶层视图，而这里要跨两个 store 协同。
 * 项目在代码里是两套独立状态——`fileStore.projectId` 决定工作区文件树的根，
 * `uiStore.activeProjectId` 是项目页当前选中的项目，侧栏切换只动前者。只说
 * 「切到某项目」而不两边都设，就会出现「文件树切了、项目页还停在旧项目」。
 *
 * 切项目会清空当前打开的文件，所以先过未保存检查：宁可返回 dirty_document
 * 让用户处理，也不静默丢掉草稿。
 */
import { useFileStore } from "../stores/fileStore";
import { useUiStore, type GallerySection, type ProjectTab } from "../stores/uiStore";

/** 直接用 uiStore 的真实类型，避免这里再定义一份而同 uiStore 漂移。 */
export type NavigationProjectTab = ProjectTab;
export type NavigationGallerySection = GallerySection;

export interface NavigationTargetInput {
  projectId?: string;
  projectTab?: NavigationProjectTab;
  gallerySection?: NavigationGallerySection;
}

/** 执行后实际停留的位置，让调用方核对「真的切过去了」而不是只看动作成功。 */
export interface NavigationStoppedAt {
  projectId: string | null;
  projectTab: string;
  gallerySection: string;
  view: string;
}

export interface NavigationTargetResult {
  ok: boolean;
  code?: "ok" | "dirty_document" | "invalid_args";
  summary: string;
  applied: string[];
  stoppedAt: NavigationStoppedAt;
}

function stoppedAt(): NavigationStoppedAt {
  const ui = useUiStore.getState();
  const files = useFileStore.getState();
  return {
    projectId: files.projectId,
    projectTab: ui.activeProjectTab,
    gallerySection: ui.gallerySection,
    view: ui.view,
  };
}

export async function applyNavigationTarget(
  input: NavigationTargetInput,
): Promise<NavigationTargetResult> {
  const applied: string[] = [];

  if (input.projectId) {
    const files = useFileStore.getState();
    if (input.projectId !== files.projectId) {
      // pendingLeave 表示上一次离开还悬着，这时再切项目会把两个状态叠在一起。
      if (files.dirty || files.pendingLeave) {
        return {
          ok: false,
          code: "dirty_document",
          summary:
            "当前文件有未保存的修改，切换项目会清掉它；先保存或明确放弃再切",
          applied,
          stoppedAt: stoppedAt(),
        };
      }
      try {
        await useFileStore.getState().setProject(input.projectId);
      } catch (error) {
        return {
          ok: false,
          code: "invalid_args",
          summary: `切换到项目 ${input.projectId} 失败：${
            error instanceof Error ? error.message : String(error)
          }`,
          applied,
          stoppedAt: stoppedAt(),
        };
      }
      applied.push("projectId");
    }
    // 文件树根与项目页选中项是两个状态，即使树已经在目标项目上也要对齐。
    useUiStore.getState().setActiveProjectId(input.projectId);
  }

  if (input.projectTab) {
    useUiStore.getState().setActiveProjectTab(input.projectTab);
    applied.push("projectTab");
  }

  if (input.gallerySection) {
    useUiStore.getState().setGallerySection(input.gallerySection);
    applied.push("gallerySection");
  }

  return {
    ok: true,
    code: "ok",
    summary: applied.length ? `applied ${applied.join(", ")}` : "already at target",
    applied,
    stoppedAt: stoppedAt(),
  };
}
