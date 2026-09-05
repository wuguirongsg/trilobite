export interface SaveMutexOptions {
  force?: boolean;
}

/**
 * 包一层"至多一个在途 + 至多一次排队重跑"的互斥，用于保护同一个保存函数。
 *
 * 笔记保存有多个触发入口（防抖定时器、最长等待定时器、Cmd+S、导航前冲刷、
 * 颜色/标签变更），它们几乎可以同时发生。若不加互斥，两个并发调用会同时
 * 读到"还没有 noteId"，各自创建一个文件，产生重复的"无标题"笔记。
 *
 * 这里不按 note/tab 维护 revision 状态机，只做最朴素的排队：保存进行中时
 * 新触发不会并发执行，只记一次"结束后再跑一次"；重跑时会重新调用 `run`，
 * 由调用方保证 `run` 内部读取的是当时最新的状态（例如通过一个始终指向最新
 * 闭包的 ref），而不是本次排队时刻的快照。
 */
export function createSaveMutex(
  run: (options?: SaveMutexOptions) => Promise<void> | void,
) {
  let inFlight = false;
  let hasPending = false;
  let pendingForce = false;

  const trigger = async (options?: SaveMutexOptions): Promise<void> => {
    if (inFlight) {
      console.debug("[autosave] saveMutex：已有保存在途，本次排队等待收尾重跑", options);
      hasPending = true;
      pendingForce = pendingForce || Boolean(options?.force);
      return;
    }
    inFlight = true;
    try {
      await run(options);
    } catch (error) {
      console.error("[autosave] saveMutex：run() 抛出异常", error);
      throw error;
    } finally {
      inFlight = false;
      if (hasPending) {
        const force = pendingForce;
        hasPending = false;
        pendingForce = false;
        await trigger({ force });
      }
    }
  };

  return trigger;
}
