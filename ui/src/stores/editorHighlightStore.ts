import { create } from "zustand";

interface EditorHighlightStore {
  term: string;
  setTerm: (term: string) => void;
  clear: () => void;
}

export const useEditorHighlightStore = create<EditorHighlightStore>((set) => ({
  term: "",
  setTerm: (term) => set({ term }),
  clear: () => set({ term: "" }),
}));
