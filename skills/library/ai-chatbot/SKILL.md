# AI chatbot (ai-chatbot)

Working already: /chat.html, saved conversations per user, daily limits, the model call. Your part is usually one file, `src/chatbot_context.py`:
- `INSTRUCTIONS`: what this assistant is for and what it must refuse;
- `facts_for(user, question)`: query the app's tables and return the rows the answer needs as short text. Only return data this user may see.
Then link /chat.html from the home page or navigation.
Never call the model from the browser or put a key in code. Never call the real model in a test: patch `chatbot_llm.complete` as tests/test_chatbot.py does (the network is off).
Without CHATBOT_API_KEY the page says the assistant is not connected; do not invent replies.
Settings: CHATBOT_API_KEY, CHATBOT_BASE_URL, CHATBOT_MODEL, CHATBOT_DAILY_PER_USER, CHATBOT_DAILY_TOTAL.
It does not read uploaded documents and does not stream replies.
