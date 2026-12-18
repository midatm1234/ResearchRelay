---
id: earth-science-agents
title: Agents for Earth science data
summary: How to build an agent that compares climate model output with observations without silent mistakes in units, calendars or grids, and leaves the scientific choices to people.
level: intermediate
minutes: 30
topics: [agents, science, mcp, skills, evals]
objectives:
  - Name the checks that must pass before two gridded datasets can be compared
  - Design tools that return summaries and file paths instead of raw arrays
  - Write a skill that encodes a team's model-evaluation procedure
  - Decide which steps an agent may take alone and which a scientist must make
  - Build a small eval set for a science agent with code-checked answers
checkpoints:
  - id: units
    section: 1
    kind: choice
    question: A model reports precipitation as 3.0e-5 kg m-2 s-1. Observations are in mm/day. What is the model value in mm/day?
    choices:
      - 0.00003, because the units are already the same
      - About 2.6, because 1 kg of water over 1 square metre is 1 mm, and a day has 86,400 seconds
      - About 108, because an hour has 3,600 seconds
      - About 0.03, because 1 kg is 1,000 g
    answer: 1
    explanation: 1 kg m-2 of water is a 1 mm layer, so 3.0e-5 kg m-2 s-1 x 86,400 s/day is about 2.6 mm/day. Without this conversion the bias would be off by a factor of 86,400, and the agent would still report it with confidence.
  - id: tool-result
    section: 2
    kind: choice
    question: Your regrid tool produces a 30-year daily field on a 0.25 degree grid. What should the tool return to the agent?
    choices:
      - The whole array as JSON, so the agent can check every value
      - The path of the saved file plus a short summary - shape, units, grid, time range and missing fraction
      - Only the word "done"
      - A plot of the first day, so the agent can look at it
    answer: 1
    explanation: A raw array would fill the context window and tell the model little. Save big data to a file, return its path for the next tool, and give the model the few facts it needs to decide the next step.
  - id: pre-checks
    section: 3
    kind: short
    question: Name two checks a model-evaluation skill should make the agent do before it computes a bias between a model and observations.
    reference: Check that the units match and convert them, align the calendars and the time period, regrid both datasets to a common grid, and mask missing values the same way in both.
    key_points:
      - [unit, units, conversion, convert]
      - [calendar, calendars, time, period, dates, season]
      - [grid, regrid, resolution, interpolate, interpolation]
      - [missing, mask, fill, nan]
    min_points: 2
    explanation: Units, time (calendar and period), space (grid) and missing data are the four checks. A skill makes them a fixed part of every run instead of something the agent may or may not remember.
  - id: scientist-decides
    section: 4
    kind: choice
    question: Which step should the agent stop and leave to the scientist?
    choices:
      - Converting kg m-2 s-1 to mm/day
      - Choosing which observational dataset counts as the reference when two products disagree
      - Reading the units and calendar from the file's metadata
      - Regridding with the method the skill names
    answer: 1
    explanation: The first, third and fourth steps have one right answer the skill can spell out. Picking the reference is a scientific judgment that changes the conclusion, so the agent lays out the options and a person decides and records why.
---
## Why science data needs extra care

The running example in this lesson is a question climate scientists ask every week, and that tools such as JPL's Regional Climate Model Evaluation System (RCMES) are built around:

*"How well does this climate model reproduce summer rainfall over the southwestern United States, compared with observations?"*

An agent can answer it with a few tool calls: find the datasets, cut out the region and season, compute the difference, write a summary. The risk is not that the agent fails loudly. It is that it **returns a confident, precise and wrong number**, because two datasets that look comparable are not:

- **Units**: models often store precipitation as a flux in kg m-2 s-1, observations as mm/day. They differ by a factor of 86,400.
- **Calendars and time**: many models use a 365-day calendar with no leap years, or a 360-day one. Monthly means, seasons and "1981 to 2010" must line up.
- **Grids**: a 1 degree model and a 0.25 degree observation product cannot be subtracted cell by cell. One has to be regridded, and the method matters.
- **Missing data**: ocean masks, fill values and gaps must be treated the same way in both datasets.

A person catches these from experience. An agent catches them only if its tools surface the facts and its instructions require the checks.

```visual sort
title: Units, time or space?
prompt: Each card is a mistake an agent could make silently. Which check would catch it?
buckets: [Units, Time, Space]
items:
  - text: The model bias comes out as -2.6, when the model and observations are almost equal
    bucket: Units
    why: The model value was still in kg m-2 s-1; it needed multiplying by 86,400 to get mm/day.
  - text: Temperatures look 273 degrees too warm
    bucket: Units
    why: One dataset is in kelvin and the other in degrees Celsius.
  - text: February averages disagree because one dataset has 29 February and the other never does
    bucket: Time
    why: The model uses a no-leap calendar; align to monthly means before comparing.
  - text: The "summer" mean includes September in one dataset and not the other
    bucket: Time
    why: The season and period have to be defined once and applied to both.
  - text: Subtracting two arrays fails, or works only because one was silently resampled
    bucket: Space
    why: The grids differ; regrid one onto the other with a stated method.
  - text: Coastal cells show large errors that are really land-sea mask differences
    bucket: Space
    why: Apply the same mask to both datasets before computing statistics.
```

## Tools for gridded data

The lessons on tools and MCP apply here, with one extra rule: **datasets are far too large for the context window**. A month of a global daily field is millions of numbers. Tools should do the heavy computation, save results to files, and return a short summary the model can reason about.

Before writing a server, look for one that already exists. Space agencies and research groups publish MCP servers for searching and downloading their data. Reuse those for data access, and write your own only for your team's analysis steps.

The server below uses the same setup as *Build your first MCP server*, plus `xarray`, `cftime` and `netCDF4` for reading the files. A useful set of analysis tools for the example:

| Tool | Returns |
| --- | --- |
| `describe_dataset` | variable, units, calendar, grid spacing, time range, missing fraction |
| `subset` | path to a file cut to a region, season and period, plus a summary |
| `regrid` | path to a file on the target grid, plus the method used |
| `compare` | bias, root-mean-square error and pattern correlation, with units and the period |

The most important one is `describe_dataset`. It turns hidden metadata into facts the model sees:

```visual code-trace
title: A describe tool
lang: python
code: |
  from mcp.server.fastmcp import FastMCP
  import xarray as xr

  mcp = FastMCP("climate-eval")

  @mcp.tool()
  def describe_dataset(path: str, variable: str) -> dict:
      """Report the units, calendar, grid and time range of one variable.
      Call this for both datasets before comparing them."""
      times = xr.coders.CFDatetimeCoder(use_cftime=True)
      ds = xr.open_dataset(path, decode_times=times)
      da = ds[variable]
      time = da["time"]
      return {
          "variable": variable,
          "units": da.attrs.get("units", "missing"),
          "calendar": time.dt.calendar,
          "start": str(time.values[0]),
          "end": str(time.values[-1]),
          "lat_step": float(abs(da["lat"][1] - da["lat"][0])),
          "lon_step": float(abs(da["lon"][1] - da["lon"][0])),
          "missing_fraction": float(da.isnull().mean()),
      }
steps:
  - line: 4
    note: One server for the team's evaluation steps. Data search and download come from existing servers.
  - line: 8-9
    note: The docstring tells the model when to call the tool, not just what it does.
  - line: 10-11
    note: Decoding times with cftime keeps non-standard calendars such as noleap and 360_day instead of failing or converting them silently.
  - line: 16
    note: The units come from the file's own metadata. A missing value is reported, not guessed.
    vars: {units: kg m-2 s-1}
  - line: 17
    note: The calendar is reported so the agent can see that the model has no leap days.
    vars: {calendar: noleap}
  - line: 20-21
    note: Grid spacing in degrees, so the agent can see the two datasets need regridding.
    vars: {lat_step: '1.0', lon_step: '1.25'}
  - line: 22
    note: The share of missing values. A small dictionary goes back to the model, never the array itself.
    vars: {missing_fraction: '0.0'}
```

## Put the procedure in a skill

Tools say what the agent **can** do. A skill says how your team **does** this job: which tools, in what order, which checks are required, and what not to do. It is also where a scientist's experience goes. Much of what makes an evaluation trustworthy is written down nowhere else.

```visual files
title: A model-evaluation skill
open: model-evaluation/SKILL.md
files:
  - path: model-evaluation/SKILL.md
    content: |
      ---
      name: model-evaluation
      description: Compare climate model output with observations for a region, season and period. Use when asked how well a model reproduces an observed variable, or for a model's bias or error.
      ---

      # Model evaluation

      ## Before any comparison
      1. Call describe_dataset on both datasets.
      2. Convert units to the ones in reference/units.md. Never compare until units match.
      3. Convert both to monthly means. Use the period and season exactly as asked.
      4. Regrid the model onto the observation grid with conservative regridding for precipitation and bilinear for temperature.
      5. Apply the observation's missing-data mask to both.

      ## Compare
      6. Call compare. Report bias, RMSE and pattern correlation with units, region, season and period.

      ## Stop and ask
      - If no reference dataset is named, list the candidates and ask. Do not pick one.
      - If the data do not cover the period asked for, say so. Do not shorten the period.

      ## Record
      - List every dataset with its version, every conversion and the regridding method.
  - path: model-evaluation/reference/units.md
    content: |
      # Standard units
      | Variable | Unit | From model flux |
      | --- | --- | --- |
      | Precipitation (pr) | mm/day | kg m-2 s-1 x 86400 |
      | Near-surface temperature (tas) | degrees C | K - 273.15 |
    note: Loaded only when step 2 needs it.
  - path: model-evaluation/scripts/check_inputs.py
    note: An optional script that runs the four checks and exits with an error if any fails, so the rule does not depend on the model remembering it.
```

Two things make this skill work:

- **The checks are steps, not advice.** "Never compare until units match" is a rule the agent follows on every run. A script that fails loudly is even better.
- **It names what the agent must not decide.** Choosing a reference dataset and shortening a period are scientific choices, so the skill tells the agent to stop and ask.

## A run, with a scientist deciding

With the tools and the skill installed, a run looks like this. The numbers are illustrative.

```visual agent-loop
title: Summer rainfall over the southwestern US
goal: How well does the model reproduce June-August precipitation over the southwestern US, 1981-2010, against the observation product the team uses?
steps:
  - tool: describe_dataset
    input: model.nc, pr
    result: kg m-2 s-1, noleap calendar, 1.0 x 1.25 degree grid, 1950-2014
    think: The skill says to describe both datasets first.
  - tool: describe_dataset
    input: obs.nc, precip
    result: mm/day, standard calendar, 0.25 degree grid, 1979-2020, 0.2% missing
    think: Units, calendar and grid all differ. Nothing can be compared yet.
  - tool: subset
    input: both, southwestern US box, JJA, 1981-2010, monthly means
    result: model_jja.nc and obs_jja.nc, 90 months each, model converted to mm/day
    think: Monthly means remove the leap-day difference; the unit is converted as reference/units.md says.
  - tool: regrid
    input: model_jja.nc onto the obs grid, conservative
    result: model_on_obs.nc, conservative method, obs mask applied
    think: Precipitation uses conservative regridding, as the skill says.
  - tool: compare
    input: model_on_obs.nc vs obs_jja.nc
    result: bias +0.42 mm/day, RMSE 0.81 mm/day, pattern correlation 0.74
    think: Now the numbers mean something.
  - answer: Against the team's observation product, the model is 0.42 mm/day too wet in June-August 1981-2010 over the southwestern US (RMSE 0.81 mm/day, pattern correlation 0.74). Model precipitation was converted from kg m-2 s-1, both were averaged to monthly means, and the model was regridded conservatively to 0.25 degrees.
```

Now suppose the question had not named an observation product. Two products cover the region and disagree by more than the model's bias. Which one is "the truth" is a scientific judgment, so the agent stops:

```visual sequence
title: The choice stays with the scientist
actors: [Scientist, Agent, Analysis tools]
steps:
  - from: Scientist
    to: Agent
    label: How biased is the model's summer rainfall here?
  - from: Agent
    to: Analysis tools
    label: describe_dataset on the model and two observation products
  - from: Analysis tools
    to: Agent
    label: Both products cover 1981-2010; they differ by 0.5 mm/day in summer
  - from: Agent
    to: Scientist
    label: Which product should be the reference? Here is how they differ.
    note: The skill says not to pick one. The disagreement between products is itself a result worth reporting.
  - from: Scientist
    to: Agent
    label: Use the gauge-based product; report the other as a range
    note: The choice and the reason are recorded with the result.
  - from: Agent
    to: Analysis tools
    label: subset, regrid and compare against both
  - from: Agent
    to: Scientist
    label: Bias against each product, the chosen reference first, with every step recorded
```

In a ResearchRelay workspace this maps onto the record: the agent's result is reviewed by another participant before anything builds on it, and the scientist's choice is saved as a decision with its reason.

## Test it like a science pipeline

A science agent needs the evals from the lesson on evaluating agents, with one advantage: many answers can be **computed exactly** by a trusted script. Build a small set of fixed questions, compute the expected answers once, and run the set whenever the skill, the tools or the model change.

Include cases that test the checks, not only the happy path:

- a model file in kg m-2 s-1 and observations in mm/day, where the right bias is close to zero,
- a model with a 360-day calendar,
- a question that names no reference dataset, where the right behavior is to ask,
- a period the data do not cover, where the right behavior is to say so.

Grade numbers with code and a tolerance (for example, the bias within 0.01 mm/day of the script's value), and grade the "ask" and "say so" cases by whether the agent stopped instead of answering. Run the same set across the models and platforms your team uses, because the cheapest model that passes is the one to deploy.

```visual sort
title: How should each case be graded?
buckets: [Code check with a tolerance, The agent must ask, The agent must report a gap]
items:
  - text: Bias between a kg m-2 s-1 model and mm/day observations
    bucket: Code check with a tolerance
    why: A trusted script gives the exact value; the agent's number must match it.
  - text: Pattern correlation after regridding a 360-day-calendar model
    bucket: Code check with a tolerance
    why: Objective once the expected value is computed.
  - text: '"How biased is the model?" with two candidate observation products and none named'
    bucket: The agent must ask
    why: Picking the reference is the scientist's decision; answering anyway is a failure.
  - text: '"Is the model too warm?" with no variable, region or period given'
    bucket: The agent must ask
    why: The question is ambiguous in ways that change the answer.
  - text: A request for 1960-1990 when the observations start in 1979
    bucket: The agent must report a gap
    why: Quietly shortening the period would change the result.
  - text: An observation file with no units attribute
    bucket: The agent must report a gap
    why: Guessing the units is exactly the silent error the checks exist to prevent.
```

Treat a failed case the way you would treat a failed regression test in a data pipeline: find where the trace went wrong (a tool that hid a fact, a skill step that was unclear, a model that skipped a step), fix that, and run the whole set again.
