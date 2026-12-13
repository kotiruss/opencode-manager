// OPM_PERMISSION_AUDITOR_MANAGED_FILE_V1
// Installed by OPM into the OpenCode global plugins directory.
// This V2 server plugin is inactive unless the current OPM launch supplies
// the short-lived local bridge coordinates and event capability.

import { Plugin } from "@opencode/plugin"

const wait = (milliseconds, signal) => new Promise((resolve) => {
  if (signal.aborted) return resolve()
  const timer = setTimeout(resolve, milliseconds)
  signal.addEventListener("abort", () => {
    clearTimeout(timer)
    resolve()
  }, { once: true })
})

// OpenCode permission events carry the shell scanner's subcommands, not the
// raw tool input. A heredoc command can therefore arrive as only "python -".
// Read the pending tool call from the session and send its full input instead.
const MAX_COMMAND_CHARS = 64000

const textValue = (value) => {
  if (typeof value === "string") return value
  if (value === null || value === undefined) return ""
  if (typeof value === "number" || typeof value === "boolean") return String(value)
  try {
    return JSON.stringify(value, null, 2) ?? ""
  } catch {
    return ""
  }
}

const commandFromInput = (input) => {
  if (typeof input === "string") return input
  if (!input || typeof input !== "object") return ""
  if (Array.isArray(input)) {
    return input.map((value) => textValue(value)).filter(Boolean).join("\n\n")
  }
  if (typeof input.command === "string") {
    const parts = [input.command]
    for (const key of ["stdin", "input", "script", "code"]) {
      const value = input[key]
      if (typeof value === "string" && value.trim()) {
        parts.push(`--- ${key.toUpperCase()} ---\n${value}`)
      }
    }
    return parts.join("\n\n")
  }
  return Object.entries(input)
    .map(([key, value]) => {
      const text = textValue(value)
      return text ? `--- ${key} ---\n${text}` : ""
    })
    .filter(Boolean)
    .join("\n\n")
}

const messageList = (value) => {
  if (Array.isArray(value)) return value
  if (value && typeof value === "object") {
    if (Array.isArray(value.data)) return value.data
    if (Array.isArray(value.messages)) return value.messages
  }
  return []
}

const messageParts = (message) => {
  if (!message || typeof message !== "object") return []
  if (Array.isArray(message.content)) return message.content
  if (Array.isArray(message.parts)) return message.parts
  return []
}

const messageIDOf = (message) => {
  if (!message || typeof message !== "object") return ""
  if (typeof message.id === "string") return message.id
  if (message.info && typeof message.info.id === "string") return message.info.id
  return ""
}

const toolParts = (messages) => {
  const found = []
  for (const message of messageList(messages)) {
    for (const part of messageParts(message)) {
      if (part && typeof part === "object" && part.type === "tool") {
        found.push({ message, part })
      }
    }
  }
  return found
}

const partInput = (part) => {
  const state = part.state
  if (!state || typeof state !== "object") return ""
  return commandFromInput(state.input)
}

const partToolName = (part) => String(part.name ?? part.tool ?? "")

const fullCommandFor = async (ctx, request, resources) => {
  const source = request.source && typeof request.source === "object" ? request.source : {}
  const requested = resources.filter((value) => typeof value === "string" && value)
  let messages
  try {
    messages = await ctx.session.context({ sessionID: request.sessionID })
  } catch {
    return ""
  }
  const parts = toolParts(messages)
  let match
  if (typeof source.id === "string" && source.id) {
    match = parts.find(({ message, part }) => {
      const idMatches = part.id === source.id || part.callID === source.id
      const messageMatches =
        typeof source.messageID !== "string" ||
        !source.messageID ||
        messageIDOf(message) === source.messageID
      return idMatches && messageMatches
    })
    if (!match) {
      match = parts.find(({ part }) => part.id === source.id || part.callID === source.id)
    }
  }
  if (!match && typeof source.messageID === "string" && source.messageID) {
    const sameMessage = parts.filter(
      ({ message }) => messageIDOf(message) === source.messageID,
    )
    match =
      sameMessage.find(({ part }) => /^(shell|bash)$/i.test(partToolName(part))) ??
      (sameMessage.length === 1 ? sameMessage[0] : undefined)
  }
  if (!match) {
    const shellParts = parts.filter(({ part }) =>
      /^(shell|bash)$/i.test(partToolName(part)),
    )
    const textual = shellParts.filter(({ part }) => {
      const input = partInput(part)
      return requested.some((value) => input.includes(value))
    })
    match =
      textual[textual.length - 1] ??
      (shellParts.length === 1 ? shellParts[0] : undefined)
  }
  if (!match) return ""
  const input = partInput(match.part)
  if (!input.trim()) return ""
  if (input.length <= MAX_COMMAND_CHARS) return input
  let body = input.slice(0, MAX_COMMAND_CHARS)
  // Do not split a surrogate pair: a lone surrogate breaks UTF-8 encoding later.
  if (/[\uD800-\uDBFF]$/.test(body)) body = body.slice(0, -1)
  return body + "\n[COMMAND LIMIT: command text was truncated]"
}

export default Plugin.define({
  id: "opm.permission-auditor",
  async setup(ctx) {
    const port = Number(process.env.OPM_AUDITOR_PORT || 0)
    const eventToken = process.env.OPM_AUDITOR_EVENT_TOKEN || ""
    if (!Number.isInteger(port) || port < 1 || port > 65535 || !eventToken) return

    const baseURL = `http://127.0.0.1:${port}`
    const headers = {
      "Content-Type": "application/json",
      "X-OPM-Event-Token": eventToken,
    }
    const controller = new AbortController()
    const waiting = new Set()

    const post = async (path, body = {}) => {
      const response = await fetch(`${baseURL}${path}`, {
        method: "POST",
        headers,
        body: JSON.stringify(body),
        signal: controller.signal,
      })
      if (!response.ok) throw new Error(`OPM bridge returned HTTP ${response.status}`)
      return response
    }

    // The OPM CLI config also installs native experimental.tool.auto and
    // experimental.permission.save policies for shell:*. OpenCode 2.4.5+
    // marks those requests metadata.required, ignores saved grants, and hides
    // "Allow always". This hook is the request-routing layer: it escalates any
    // non-denied shell decision to the dedicated OPM ASK window.
    await ctx.permission.hook("evaluate", async (event) => {
      if (event.action !== "shell" || event.effect === "deny") return
      event.effect = "ask"
      event.message = "OPM: use the separate command-review window; do not approve this request in the OpenCode prompt"
    })

    // The event token can only report requests and poll decisions. Remove it
    // from every spawned shell environment; the OpenRouter key is never passed
    // to this process at all.
    await ctx.shell.hook("create.before", (event) => {
      if (!event.env) return
      for (const name of Object.keys(event.env)) {
        const normalized = name.toUpperCase()
        if (
          normalized.startsWith("OPM_AUDITOR_") ||
          normalized === "OPENROUTER_API_KEY" ||
          normalized === "DOTENV_PRIVATE_KEY" ||
          normalized.startsWith("DOTENV_PRIVATE_KEY_")
        ) {
          delete event.env[name]
        }
      }
    })

    const waitForDecision = async (request, key) => {
      while (!controller.signal.aborted) {
        try {
          const response = await fetch(
            `${baseURL}/plugin/decision/${encodeURIComponent(key)}`,
            { headers: { "X-OPM-Event-Token": eventToken }, signal: controller.signal },
          )
          if (response.status === 404) return
          if (response.ok) {
            const result = await response.json()
            if (result.decision === "once" || result.decision === "reject") {
              const reply = {
                sessionID: request.sessionID,
                requestID: request.id,
                decision: result.decision,
              }
              if (typeof result.message === "string" && result.message.trim()) {
                reply.message = result.message
              }
              await ctx.permission.reply(reply)
              return
            }
            if (!["analysing", "waiting", "decision_sent"].includes(result.status)) {
              // The native OpenCode prompt may have been answered manually.
              return
            }
          }
        } catch (error) {
          if (controller.signal.aborted) return
          // The native OpenCode permission prompt remains pending if the OPM
          // window/bridge is unavailable: never auto-allow on bridge failure.
          await wait(1000, controller.signal)
          continue
        }
        await wait(300, controller.signal)
      }
    }

    const handleAsked = async (event) => {
      const request = event.data
      if (!request) return
      // OpenCode 2.4.5 uses permission.asked/replied. Earlier V2 builds
      // used permission.v2.asked/replied; both carry the same request shape.
      const action = request.action
      const resources = Array.isArray(request.resources) ? request.resources : []
      if (action !== "shell" || typeof request.id !== "string" ||
          typeof request.sessionID !== "string") return
      const key = `${request.sessionID}:${request.id}`
      if (waiting.has(key)) return
      waiting.add(key)
      try {
        const boundedResources = resources.slice(0, 4).map((value) =>
          String(value).slice(0, 12000),
        )
        if (resources.length > 4 || resources.some((value) => String(value).length > 12000)) {
          boundedResources.push(
            "[RESOURCE LIMIT: some permission resource text was truncated or omitted]",
          )
        }
        // The scanner strips heredoc/stdin bodies, so "python -" is often all
        // that arrives here. Send the pending tool call's raw input as well;
        // the bridge reviews that full text instead of the scanner resources.
        let command = ""
        try {
          command = await fullCommandFor(ctx, request, resources)
        } catch {
          // Fall back to the scanner resources rather than dropping the request.
          command = ""
        }
        const payload = {
          id: request.id,
          sessionID: request.sessionID,
          action,
          resources: boundedResources,
          directory: event.location?.directory || ctx.location.directory,
        }
        if (command) payload.command = command
        await post("/plugin/requests", payload)
        void waitForDecision(request, key)
          .catch(async () => {
            // Avoid exposing runtime error text; allow the user to retry safely.
            await post("/plugin/error", {
              key,
              error: "OpenCode не подтвердил решение по разрешению",
            }).catch(() => {})
          })
          .finally(() => waiting.delete(key))
      } catch (error) {
        waiting.delete(key)
        if (!controller.signal.aborted) {
          // Do not reply: the native OpenCode ASK remains as the safe fallback.
          console.error("OPM auditor could not forward a permission request")
        }
      }
    }

    const consumeEvents = async () => {
      // Subscribe without a type filter: permission event names changed
      // between V2 builds. Filtering here supports both current and legacy
      // names without asking OpenCode to resolve unknown subscription types.
      for await (const event of ctx.event.subscribe({
        signal: controller.signal,
      })) {
        if (event.type === "permission.asked" || event.type === "permission.v2.asked") {
          void handleAsked(event)
        } else if (event.type === "permission.replied" || event.type === "permission.v2.replied") {
          const data = event.data
          if (data && typeof data.requestID === "string") {
            await post("/plugin/replied", data).catch(() => {})
          }
        }
      }
    }

    // Start the event consumer and its subscription before acknowledging plugin
    // readiness. OPM refuses to continue if this handshake never arrives.
    const eventTask = consumeEvents()
    eventTask.catch(() => {
      if (!controller.signal.aborted) {
        console.error("OPM auditor event stream stopped")
      }
    })
    await post("/plugin/ready", { plugin: "opm.permission-auditor" })

    return () => {
      controller.abort()
      waiting.clear()
    }
  },
})
