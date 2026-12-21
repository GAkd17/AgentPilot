// Pi reads this trial-local model catalog after Node loads the relay.
import { openSync, readFileSync, writeFileSync } from 'node:fs'
import { createConnection, createServer } from 'node:net'
import { basename, dirname, join } from 'node:path'

const socket = process.env.RSI_PI_PROVIDER_SOCKET
const directory = openSync(dirname(socket), 'r')
const socketPath = '/proc/self/fd/' + directory + '/' + basename(socket)
const relay = createServer(client => {
  const host = createConnection({ path: socketPath })
  client.unref()
  host.unref()
  client.on('error', () => host.destroy())
  host.on('error', () => client.destroy())
  client.on('close', () => host.destroy())
  client.pipe(host).pipe(client)
})
await new Promise((resolve, reject) => {
  relay.once('error', reject)
  relay.listen(0, '127.0.0.1', resolve)
})
relay.unref()

// Pi uses undici's environment proxy dispatcher. The local hop must stay local.
const noProxy = [process.env.no_proxy ?? process.env.NO_PROXY, '127.0.0.1'].filter(Boolean).join(',')
process.env.no_proxy = process.env.NO_PROXY = noProxy

const catalog = join(process.env.PI_CODING_AGENT_DIR, 'models.json')
const config = JSON.parse(readFileSync(catalog, 'utf8'))
const provider = config.providers[process.env.RSI_PI_MODEL_PROVIDER]
// The original provider name and host/path remain available for Pi's
// URL-based compatibility checks, while all HTTP traffic goes to this trial.
provider.baseUrl = 'http://127.0.0.1:' + relay.address().port + process.env.RSI_PI_ROUTE_PREFIX
writeFileSync(catalog, JSON.stringify(config))
