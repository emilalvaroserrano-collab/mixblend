import { execFile } from "node:child_process"
import { dirname, resolve } from "node:path"
import { fileURLToPath } from "node:url"
import { promisify } from "node:util"

const executeFile = promisify(execFile)
const root = resolve(dirname(fileURLToPath(import.meta.url)), "../../..")

export default {
  id: "mixamo.studio",
  async setup(ctx) {
    await ctx.command.transform((editor) => {
      editor.add({
        name: "studio-audio",
        description: "Produce a synchronized Blender animation from a local WAV, MP3, or M4A narration",
        async execute({ sessionID, prompt }) {
          const text = (prompt.text ?? "").trim()
          const quoted = (text.startsWith('"') && text.endsWith('"')) ||
            (text.startsWith("'") && text.endsWith("'"))
          const audio = quoted ? text.slice(1, -1) : text
          if (!audio || !/\.(wav|mp3|m4a)$/i.test(audio) || audio.includes("\0")) {
            throw new Error("Usage: /studio-audio <local WAV, MP3, or M4A path>")
          }
          try {
            const result = await executeFile(resolve(root, "studio-audio"), ["--", audio], {
              cwd: root,
              timeout: 900_000,
              env: { ...process.env, PATH: "/opt/homebrew/bin:" + (process.env.PATH ?? "") },
            })
            await ctx.session.synthetic({ sessionID, text: result.stdout.trim(), resume: false })
          } catch (error) {
            throw new Error(error.stderr?.trim() || error.message)
          }
        },
      })
    })
  },
}
