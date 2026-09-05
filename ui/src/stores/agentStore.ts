import { create } from "zustand";
import type { Message } from "../components/agent/types";
import { genId } from "../components/agent/convStorage";

interface AgentStore {
  convId: string;
  messages: Message[];
  streaming: boolean;
  setConvId: (id: string) => void;
  setMessages: (updater: Message[] | ((prev: Message[]) => Message[])) => void;
  setStreaming: (v: boolean) => void;
}

export const useAgentStore = create<AgentStore>((set) => ({
  convId: genId(),
  messages: [],
  streaming: false,
  setConvId: (id) => set({ convId: id }),
  setMessages: (updater) =>
    set((state) => ({
      messages: typeof updater === "function" ? updater(state.messages) : updater,
    })),
  setStreaming: (streaming) => set({ streaming }),
}));
