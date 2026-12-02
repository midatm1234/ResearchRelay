---
id: tool-use
title: Tools and the agent loop
summary: How function calling works, how to write the loop yourself, and how to design tools a model can use well.
level: beginner
minutes: 25
topics: [agents, tools]
objectives:
  - Describe a tool definition - name, description and input schema
  - Trace one round trip of a tool call between model and code
  - Write the core agent loop with a stopping condition
  - Design tools with clear names, descriptions and helpful errors
checkpoints:
  - id: who-runs
    section: 1
    kind: choice
    question: When a model "calls" a tool, who actually executes it?
    choices:
      - The model provider's servers always run every tool
      - Your application code runs it and sends the result back to the model
      - The model runs it internally while it generates text
      - The user's browser runs it automatically
    answer: 1
    explanation: For tools you define, the model only returns a structured request (tool name plus arguments). Your code decides whether and how to run it, then sends back the result.
  - id: loop-stop
    section: 3
    kind: short
    question: Your agent loop sometimes runs forever. Name two safeguards you would add.
    reference: Stop when the model stops asking for tools, and also enforce a maximum number of steps, a time limit or a cost budget; return errors to the model instead of retrying blindly.
    key_points:
      - [max, maximum, limit, cap, budget, steps, iterations, turns]
      - [timeout, time limit, deadline, time]
      - [stop, done, final answer, no tool, end]
      - [cost, tokens, budget, money]
    min_points: 2
    explanation: The natural stop is "no more tool calls", but always add hard limits (steps, time, tokens or money) so a confused model cannot loop forever.
  - id: good-description
    section: 4
    kind: choice
    question: Which tool description will a model use most reliably?
    choices:
      - "get_data: gets data"
      - "search_orders: Find a customer's orders by email. Returns up to 20 orders, newest first. Use when the user asks about order status or history."
      - "tool1: Use this tool"
      - "orders: Accepts a JSON blob and does the right thing with it"
    answer: 1
    explanation: The model only knows what the name, description and schema tell it. Say what the tool does, what it returns, its limits, and when to use it.
---
## Tool definitions

A **tool** (also called a **function**) is an action your application offers the model. You describe each tool to the model with three things:

- **name**: short and specific, like `search_orders`.
- **description**: what it does, what it returns and when to use it. The model reads this to decide.
- **input schema**: a JSON Schema describing the arguments.

```visual code-map
title: From tool definition to tool call
caption: Hover or tap a highlight to see how the model's call follows the definition you sent.
left:
  title: Tool definition (you send it)
  code: |
    {
      "name": "get_weather",
      "description": "Current weather for a city. Returns temperature in Celsius and a short summary.",
      "input_schema": {
        "type": "object",
        "properties": {
          "city": {"type": "string", "description": "City name, for example Paris"}
        },
        "required": ["city"]
      }
    }
right:
  title: Tool call (the model replies)
  code: |
    {
      "type": "tool_use",
      "id": "call_1",
      "name": "get_weather",
      "input": {"city": "Paris"}
    }
links:
  - left: '"name": "get_weather"'
    right: '"name": "get_weather"'
    label: The call names a tool you offered
  - left: '"description": "Current weather for a city. Returns temperature in Celsius and a short summary."'
    label: The description is how the model decides to use it
  - left: '"city": {"type": "string", "description": "City name, for example Paris"}'
    right: '"input": {"city": "Paris"}'
    label: The arguments follow the input schema
  - left: '"required": ["city"]'
    label: Required fields appear in every call
  - right: '"id": "call_1"'
    label: The id ties the result you send back to this call
```

The model never runs the tool. When it wants to use one, it replies with a structured **tool call**: the tool's name and arguments that match the schema. **Your code** runs the tool and sends the result back.

Different providers use slightly different field names (for example `input_schema` or `parameters`), but the idea is the same everywhere.

## One round trip

1. You send: the system prompt, the tool definitions and the user's message, *"Should I take an umbrella in Paris?"*
2. The model replies with a tool call: `get_weather({"city": "Paris"})`.
3. Your code calls a real weather API and gets `{"temp_c": 14, "summary": "light rain"}`.
4. You send the conversation again, now including the tool call and its **tool result**.
5. The model replies with text: *"Yes. It is 14 °C with light rain in Paris."*


```visual sequence
title: One round trip, message by message
caption: The payloads use the Anthropic Messages API's field names; other providers name them slightly differently.
actors: [Your code, Model, Weather API]
steps:
  - from: Your code
    to: Model
    label: system prompt + tools + question
    note: Request 1. The model sees the tool definitions and the question, "Should I take an umbrella in Paris?"
    detail: |
      {"tools": [{"name": "get_weather", "description": "...", "input_schema": {...}}],
       "messages": [{"role": "user", "content": "Should I take an umbrella in Paris?"}]}
  - from: Model
    to: Your code
    label: 'tool call: get_weather("Paris")'
    note: The model does not fetch the weather. It replies with a structured request for your code to do it.
    detail: |
      {"type": "tool_use", "id": "call_1", "name": "get_weather", "input": {"city": "Paris"}}
  - from: Your code
    to: Weather API
    label: GET /weather?city=Paris
    note: Your code runs the tool, here by calling a real weather service.
  - from: Weather API
    to: Your code
    label: '{"temp_c": 14, "summary": "light rain"}'
    note: The tool returns data. Short, relevant results keep the context clean.
  - from: Your code
    to: Model
    label: whole conversation + tool result
    note: Request 2 sends everything again, now with the tool call and its result. The model remembers nothing between requests.
    detail: |
      {"messages": [
        {"role": "user", "content": "Should I take an umbrella in Paris?"},
        {"role": "assistant", "content": [{"type": "tool_use", "id": "call_1", ...}]},
        {"role": "user", "content": [{"type": "tool_result", "tool_use_id": "call_1",
                                      "content": "{\"temp_c\": 14, \"summary\": \"light rain\"}"}]}]}
  - from: Model
    to: Your code
    label: '"Yes. It is 14 °C with light rain."'
    note: No tool call this time, so this is the final answer and the loop ends.
```

Notice that the conversation grows with every step. The model sees the whole history each time, because it does not remember anything between requests.

## The agent loop

Repeat that round trip until the model stops asking for tools. Here it is as provider-neutral Python pseudocode; step through it to see the umbrella question go round the loop twice:

```visual code-trace
title: Trace the loop for the umbrella question
lang: python
code: |
  def run_agent(goal, tools, call_model, max_steps=10):
      messages = [{"role": "user", "content": goal}]
      for step in range(max_steps):
          reply = call_model(messages, tools)          # one model request
          messages.append(reply.as_message())
          if not reply.tool_calls:                     # natural stop: a final answer
              return reply.text
          for call in reply.tool_calls:                # the model may ask for several
              try:
                  result = tools[call.name](**call.arguments)
              except Exception as error:               # errors go back to the model
                  result = f"Error: {error}"
              messages.append(tool_result(call.id, result))
      return "Stopped: step limit reached"             # hard stop
steps:
  - line: 1
    note: The agent gets a goal, the tools it may use, a way to call the model, and a step limit.
    vars: {goal: '"Should I take an umbrella in Paris?"'}
  - line: 2
    note: The conversation starts with just the user's goal.
    vars: {messages: '[user]'}
  - line: 3
    note: First pass through the loop.
    vars: {step: '0'}
  - line: 4
    note: One model request with the whole conversation and the tool definitions. The model asks for a tool.
    vars: {reply: 'tool call: get_weather(city="Paris")'}
  - line: 5
    note: The model's reply is added to the conversation.
    vars: {messages: '[user, assistant]'}
  - line: 6
    note: The reply contains a tool call, so the loop does not return yet.
  - line: 8
    note: Handle each tool call the model asked for (here, just one).
    vars: {call: 'get_weather(city="Paris")'}
  - line: 10
    note: Your code runs the real tool. If it raised an error, lines 11-12 would send the error text back instead.
    vars: {result: '{"temp_c": 14, "summary": "light rain"}'}
  - line: 13
    note: The result goes into the conversation, tagged with the call's id.
    vars: {messages: '[user, assistant, tool_result]'}
  - line: 3
    note: Second pass through the loop.
    vars: {step: '1'}
  - line: 4
    note: The model now sees the weather and answers in plain text.
    vars: {reply: 'text: "Yes. It is 14 °C with light rain."'}
  - line: 5
    note: The answer joins the conversation.
    vars: {messages: '[user, assistant, tool_result, assistant]'}
  - line: 6-7
    note: No tool calls, so the agent returns the answer. If the model never stopped, line 14 would end the run after max_steps.
```

Three habits make loops robust:

- **Always have a hard limit**: steps, time and token cost, not just "until the model says done".
- **Send errors back as results.** The model can often fix a bad argument when it sees the error message.
- **Log every step** so you can see why an agent did something.

Most SDKs also offer a helper that runs this loop for you. Writing it once yourself is the best way to understand what those helpers do.

## Designing good tools

The model decides from the name, description and schema alone, so treat them as documentation for a new teammate:

- **One clear job per tool.** `search_orders` and `cancel_order` beat one `orders` tool with a `mode` argument.
- **Say when to use it** in the description, and what it returns.
- **Constrain inputs** with the schema: enums for fixed choices, required fields, descriptions on each property.
- **Return what the model needs, not everything.** A short, relevant result beats a 50,000-character dump that fills the context window.
- **Make errors actionable**: `"No city named 'Pariss'. Did you mean 'Paris'?"` helps the model recover; `"Error 500"` does not.
- **Keep dangerous actions separate**, and require confirmation for anything irreversible such as deleting data, sending email or spending money.


```visual sort
title: Helps or hurts the model?
prompt: The model decides from names, descriptions, schemas and results alone. Which of these help it?
buckets: [Helps the model, Hurts the model]
items:
  - text: Two tools, search_orders and cancel_order
    bucket: Helps the model
    why: One clear job per tool makes the choice obvious.
  - text: One orders tool with a mode argument
    bucket: Hurts the model
    why: The model has to guess the modes; split it into tools with one job each.
  - text: An error that just says "Error 500"
    bucket: Hurts the model
    why: There is nothing to act on, so the model cannot recover.
  - text: An error that says "No city named Pariss. Did you mean Paris?"
    bucket: Helps the model
    why: Actionable errors let the model fix its own mistake.
  - text: A search result with the top five hits and their IDs
    bucket: Helps the model
    why: Short and relevant; the model can fetch details by ID.
  - text: A search result that dumps 50,000 characters
    bucket: Hurts the model
    why: It floods the context window with noise.
  - text: A status argument limited to the values open or closed
    bucket: Helps the model
    why: The schema rules out invalid values.
  - text: A description that says "Does stuff with orders"
    bucket: Hurts the model
    why: The model cannot tell when to use it or what it returns.
```
