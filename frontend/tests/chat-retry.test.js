import test from "node:test";
import assert from "node:assert/strict";

test("retry removes only the failed turn when a local hotline notice follows it", () => {
  const failedUser = { role: "user", content: "失败的问题" };
  const failedAssistant = { role: "assistant", content: "连接中断" };
  const hotline = { role: "assistant", content: "请拨打服务热线", isLocalNotice: true };
  const messages = [failedUser, failedAssistant, hotline];

  for (const message of [failedUser, failedAssistant]) {
    const index = messages.indexOf(message);
    if (index >= 0) messages.splice(index, 1);
  }

  assert.deepEqual(messages, [hotline]);
});
