let lastTitle = '';
let debounceTimer = null;

const TITLE_SUFFIXES = [
  /\s*[-|–—]\s*ChatGPT.*$/i,
  /\s*[-|–—]\s*Claude.*$/i,
  /\s*[-|–—]\s*Gemini.*$/i,
  /\s*[-|–—]\s*Qwen.*$/i,
  /\s*[-|–—]\s*DeepSeek.*$/i,
  /\s*[-|–—]\s*Grok.*$/i,
  /\s*[-|–—]\s*Perplexity.*$/i,
  /\s*[-|–—]\s*Manus.*$/i,
  /\s*[-|–—]\s*MiniMax.*$/i,
  /\s*[-|–—]\s*Яндекс.*$/i,
  /\s*[-|–—]\s*Alice.*$/i,
  /\s*[-|–—]\s*Chat.*$/i,
  /\s*[-|–—]\s*AI.*$/i,
  /\s*[-|–—]\s*Assistant.*$/i,
  /\s*[-|–—]\s*Новый чат.*$/i,
  /\s*[-|–—]\s*New chat.*$/i
];

function extractChatTitle() {
  let title = document.title;
  for (const pattern of TITLE_SUFFIXES) {
    title = title.replace(pattern, '');
  }
  title = title.trim();
  
  if (!title || title.length < 3) return null;
  if (/^(New chat|Новый чат|Chat|Чат)$/i.test(title)) return null;
  
  return title;
}

function sendTitleToServer(title) {
  try {
    browser.runtime.sendMessage({
      type: 'UPDATE_TITLE',
      title: title
    });
    console.log("[LLM Hub] Заголовок отправлен в background:", title);
  } catch (err) {
    console.log("[LLM Hub] Ошибка отправки:", err.message);
  }
}

function handleTitleChange() {
  const currentTitle = extractChatTitle();
  if (!currentTitle || currentTitle === lastTitle) return;
  
  clearTimeout(debounceTimer);
  debounceTimer = setTimeout(() => {
    const stableTitle = extractChatTitle();
    if (stableTitle && stableTitle !== lastTitle) {
      lastTitle = stableTitle;
      sendTitleToServer(stableTitle);
    }
  }, 1500); // Ждем 1.5 сек стабильности заголовка
}

console.log("[LLM Hub] Мониторинг заголовков запущен на", window.location.hostname);

// Запускаем проверку
setInterval(handleTitleChange, 3000);
handleTitleChange();

// Следим за изменениями тега <title>
const titleEl = document.querySelector('title');
if (titleEl) {
  const observer = new MutationObserver(() => handleTitleChange());
  observer.observe(titleEl, { childList: true, characterData: true, subtree: true });
}