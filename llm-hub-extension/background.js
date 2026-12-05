const LLM_DOMAINS = [
  "chat.qwen.ai",
  "chatgpt.com",
  "manus.im",
  "gemini.google.com",
  "chat.deepseek.com",
  "grok.com",
  "alice.yandex.ru",
  "perplexity.ai",
  "chat.z.ai",
  "minimax.io"
];

browser.tabs.onUpdated.addListener((tabId, changeInfo, tab) => {
  if (!changeInfo.url) return;
  if (!tab.active) return;
  
  const url = changeInfo.url;
  let hostname;
  try {
    hostname = new URL(url).hostname;
  } catch {
    return;
  }
  
  const isLLM = LLM_DOMAINS.some(d => hostname === d || hostname.endsWith("." + d));
  if (!isLLM) return;
  
  sendUrlToHub(url);
});

browser.runtime.onMessage.addListener((message, sender) => {
  if (message.type === 'UPDATE_TITLE') {
    console.log("[LLM Hub Sync] Получен заголовок:", message.title);
    handleTitleUpdate(message.title);
  }
});

async function sendUrlToHub(url) {
  try {
    const response = await fetch("http://127.0.0.1:5000/api/update_url_from_extension", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ url: url })
    });
    
    if (response.ok) {
      console.log("[LLM Hub Sync] URL отправлен:", url);
    } else {
      console.warn("[LLM Hub Sync] Сервер ответил ошибкой:", response.status);
    }
  } catch (err) {
    console.log("[LLM Hub Sync] Сервер недоступен:", err.message);
  }
}

async function handleTitleUpdate(title) {
  try {
    const activeRes = await fetch("http://127.0.0.1:5000/api/active_chat");
    if (!activeRes.ok) {
      console.log("[LLM Hub Sync] Не удалось получить активный чат");
      return;
    }
    
    const activeData = await activeRes.json();
    if (!activeData || !activeData.chat_id) {
      console.log("[LLM Hub Sync] Нет активного чата");
      return;
    }
    
    const response = await fetch(`http://127.0.0.1:5000/api/chats/${activeData.chat_id}/update_title`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ title: title })
    });
    
    if (response.ok) {
      console.log("[LLM Hub Sync] Заголовок обновлён:", title);
    } else {
      console.warn("[LLM Hub Sync] Ошибка обновления заголовка:", response.status);
    }
  } catch (err) {
    console.log("[LLM Hub Sync] Сервер недоступен:", err.message);
  }
}