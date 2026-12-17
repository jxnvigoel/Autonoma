## Autonoma-
Autonoma is a virtual AI company that takes a client's project from brief to final delivery no human team required. AI agents handle planning, design, coding (via Claude/Codex), and testing, with human approval at key milestones. One dashboard tracks the entire journey: order received, work in progress, client feedback, final delivery.
# Problem statement
Building a product requires a full team -> a business analyst, product manager, architect, engineers, testers, and DevOps. Most early-stage founders and small startups can't afford to hire that team, and even if they could, they don't have the time to recruit, manage, and coordinate one. This forces founders to either delay building their product, compromise on quality by doing everything themselves, or burn through limited funding on hires before they've even validated their idea.
## Solution
Autonoma is a virtual AI company that turns a single client brief into a shipped product with no human team required. A client describes what they want, and a chain of AI agents (Business Analyst, Product Manager, Architect, Engineer, QA, DevOps) takes it from requirements to a deployed, working product  each agent powered by a real LLM (Claude, Codex, GPT) acting as an "employee" in their role. Human approval gates sit at key milestones, so the client stays in control without needing to manage a team. Built for founders and startups who can't afford or don't have time to hire a full team, Autonoma replaces the cost of hiring with the cost of AI  giving anyone the ability to run product development like a company of one.

## Run it on your computer

The agents run on Groq by default. They can also run on a local model through [Ollama](https://ollama.com).

**You need**

- Node.js 22.12 or newer (the current LTS from nodejs.org)
- Python 3.9 or newer
- A Groq API key (free at console.groq.com/keys)

**Set up (once)**

```
npm install
python3 -m pip install -r requirements.txt
```

On Windows use `python` instead of `python3`. The app asks for your own Groq key (and an optional OpenRouter key) at first start; change them later in Settings > API keys. You can also copy `.env.example` to `.env` and put your key after `GROQ_API_KEY=`. Check the setup with:

```
npm run doctor
```

It checks Node, Python, the key and the models, and prints the exact command for anything that is missing.

**Start**

```
npm run dev
```

The header shows "Engine Ready" and the model name when the agents can work.

**Groq's free limits**

The free plan allows about 200,000 tokens a day and 8,000 tokens a minute for each model. A PRD plus an architecture can use more than that, so a run may pause and wait for the limit to reset. The app shows the wait on the agent's desk.

**Running on Ollama instead**

Set `"cloud_enabled": false` in `config/model_router.json`, install Ollama, and download one model: `ollama pull qwen2.5-coder:7b` (8 GB of memory) or `ollama pull qwen2.5-coder:14b` (16 GB or more). No key is needed. A laptop model is slower and weaker than Groq's large model: long steps take minutes and the Judge may send work back more often.
