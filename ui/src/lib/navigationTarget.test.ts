/**
 * 界面目标导航的四条边界。
 *
 * 1. 切项目要同时对齐两处状态（工作区树根 + 项目页选中项）；
 * 2. 有未保存修改时切项目必须拦下，不能静默丢草稿；
 * 3. 已在目标项目上时不重复切树，但仍要对齐项目页；
 * 4. 返回的 stoppedAt 是执行后的真实位置，而不是请求值。
 */
import { beforeEach, describe, expect, it, vi } from "vitest";

const listWorkspaceDir = vi.fn(async () => [] as unknown[]);

vi.mock("./tauri", () => ({
  api: {
    listWorkspaceDir: () => listWorkspaceDir(),
    readWorkspaceFile: vi.fn(),
    resolveWorkspacePath: vi.fn(),
    writeWorkspaceFile: vi.fn(),
  },
}));

import { useFileStore } from "../stores/fileStore";
import { useUiStore } from "../stores/uiStore";
import { applyNavigationTarget } from "./navigationTarget";

function resetState() {
  useFileStore.setState({
    projectId: "p1",
    current: null,
    draft: "",
    dirty: false,
    pendingLeave: null,
  });
  useUiStore.setState({
    view: "workspace",
    activeProjectId: "p1",
    activeProjectTab: "overview",
    gallerySection: "resources",
  });
}

describe("applyNavigationTarget", () => {
  beforeEach(() => {
    listWorkspaceDir.mockClear();
    resetState();
  });

  it("切项目时同时对齐工作区树根与项目页选中项", async () => {
    const result = await applyNavigationTarget({ projectId: "p2", projectTab: "tasks" });

    expect(result.ok).toBe(true);
    expect(useFileStore.getState().projectId).toBe("p2");
    expect(useUiStore.getState().activeProjectId).toBe("p2");
    expect(useUiStore.getState().activeProjectTab).toBe("tasks");
    expect(result.applied).toEqual(["projectId", "projectTab"]);
  });

  it("有未保存修改时拦下切换，不丢草稿也不切树", async () => {
    useFileStore.setState({ dirty: true });

    const result = await applyNavigationTarget({ projectId: "p2" });

    expect(result.ok).toBe(false);
    expect(result.code).toBe("dirty_document");
    expect(useFileStore.getState().projectId).toBe("p1");
    expect(useUiStore.getState().activeProjectId).toBe("p1");
    expect(listWorkspaceDir).not.toHaveBeenCalled();
  });

  it("已在目标项目上时不重复切树，但仍对齐项目页", async () => {
    // 模拟「树已经在 p1、项目页停在别处」的分裂状态。
    useUiStore.setState({ activeProjectId: "p9" });

    const result = await applyNavigationTarget({ projectId: "p1" });

    expect(result.ok).toBe(true);
    expect(result.applied).toEqual([]);
    expect(listWorkspaceDir).not.toHaveBeenCalled();
    expect(useUiStore.getState().activeProjectId).toBe("p1");
  });

  it("Gallery 分区可以直接切，stoppedAt 反映真实位置", async () => {
    const result = await applyNavigationTarget({ gallerySection: "databases" });

    expect(useUiStore.getState().gallerySection).toBe("databases");
    expect(result.stoppedAt.gallerySection).toBe("databases");
    expect(result.stoppedAt.projectId).toBe("p1");
  });
});
