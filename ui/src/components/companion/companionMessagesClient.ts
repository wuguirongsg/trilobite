import { invoke } from "@tauri-apps/api/core";

export interface CompanionMessage {
  message_id: string;
  conversation_id: string;
  task_id: string | null;
  thread_id: string;
  seq: number;
  channel: "user_b" | "a_b";
  sender: "user" | "agent_b" | "agent_a";
  recipient: "user" | "agent_b" | "agent_a";
  kind: string;
  content: string;
  task_revision: number;
  project_id: string | null;
  binding_version: number | null;
  created_at: number;
}

export async function submitCompanionUserMessage(args: {
  conversationId: string;
  content: string;
  requestId: string;
}): Promise<CompanionMessage> {
  const result = await invoke<{ message: CompanionMessage }>("submit_companion_user_message", {
    id: args.conversationId,
    content: args.content,
    requestId: args.requestId,
  });
  return result.message;
}

export async function listCompanionMessages(args: {
  conversationId: string;
  threadId: string;
  afterSeq?: number;
  limit?: number;
}): Promise<CompanionMessage[]> {
  const result = await invoke<{ messages: CompanionMessage[] }>("list_companion_messages", {
    id: args.conversationId,
    threadId: args.threadId,
    afterSeq: args.afterSeq ?? 0,
    limit: args.limit ?? 100,
  });
  return result.messages;
}
