import { render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter } from 'react-router-dom'
import { beforeEach, expect, test, vi } from 'vitest'
import * as api from '../api.js'
import App from '../App.jsx'

vi.mock('../api.js', async (original) => ({
  ...(await original()),
  getMe: vi.fn(),
  getSettings: vi.fn(),
  addSetting: vi.fn(),
  deleteSetting: vi.fn(),
  goToSignIn: vi.fn(),
  signOut: vi.fn(),
  listFlags: vi.fn(),
  getFlag: vi.fn(),
  createFlag: vi.fn(),
  editFlag: vi.fn(),
  deleteFlag: vi.fn(),
  changeState: vi.fn(),
  getHistory: vi.fn(),
}))

const state = (status, tenants = [], version = 1, regions = []) => ({
  status,
  tenants,
  regions,
  tenant_count: tenants.length,
  version,
})

const makeFlag = (key = 'checkout') => ({
  key,
  name: `Name of ${key}`,
  description: '',
  owner: 'payments',
  version: 1,
  environments: { dev: state('OFF'), staging: state('TARGETED', ['acme', 'globex']), prod: state('OFF', ['acme']) },
})

const settings = (environments = [], regions = []) => ({
  environments: ['dev', 'staging', 'prod', ...environments],
  regions: ['eu', 'il', 'us', ...regions],
})

const conflict = () =>
  new api.ApiError(409, 'VERSION_CONFLICT', 'This environment was changed by someone else.', {
    current_version: 5,
  })

const signedInAs = (...roles) =>
  api.getMe.mockResolvedValue({ username: 'dana', name: 'Dana', roles })

beforeEach(() => {
  vi.resetAllMocks()
  signedInAs('manager', 'developer')
  api.getSettings.mockResolvedValue(settings())
  api.listFlags.mockResolvedValue({ items: [makeFlag()], next_cursor: null })
  api.getFlag.mockResolvedValue(makeFlag())
  api.changeState.mockImplementation(async (_key, _env, change) =>
    state(change.status, change.tenants ?? ['acme'], change.version + 1, change.regions),
  )
})

function open(path = '/') {
  render(
    <MemoryRouter initialEntries={[path]}>
      <App />
    </MemoryRouter>,
  )
  return userEvent.setup()
}

const badge = (env) => screen.findByRole('button', { name: new RegExp(`^checkout in ${env}:`) })
const button = (name) => screen.getByRole('button', { name })
const card = async (env) => within(await screen.findByRole('form', { name: env }))

// --- list ---

test('quick change applies directly outside prod', async () => {
  const user = open()
  await user.click(await badge('dev'))
  await user.click(button('On for everyone'))
  expect(api.changeState).toHaveBeenCalledWith('checkout', 'dev', { status: 'ON', version: 1 })
  expect((await badge('dev')).textContent).toBe('On for everyone')
  expect(api.listFlags).toHaveBeenCalledTimes(1)
})

test('quick change in prod needs confirmation', async () => {
  const user = open()
  await user.click(await badge('prod'))
  await user.click(button('On for everyone'))
  await user.click(button('Cancel'))
  expect(api.changeState).not.toHaveBeenCalled()

  await user.click(await badge('prod'))
  await user.click(button('Targeted')) // reuses the stored list
  await user.click(button('Change prod'))
  expect(api.changeState).toHaveBeenCalledWith('checkout', 'prod', { status: 'TARGETED', version: 1 })
})

test('quick change to targeted without tenants opens the details', async () => {
  const user = open()
  await user.click(await badge('dev'))
  await user.click(button('Targeted'))
  await card('dev')
  expect(api.changeState).not.toHaveBeenCalled()
})

test('quick change conflict offers a reload', async () => {
  api.changeState.mockRejectedValueOnce(conflict())
  const fresh = makeFlag()
  fresh.environments.dev = state('ON', [], 5)
  api.getFlag.mockResolvedValue(fresh)
  const user = open()
  await user.click(await badge('dev'))
  await user.click(button('On for everyone'))
  await screen.findByRole('alert')
  expect((await badge('dev')).textContent).toBe('Off')
  await user.click(button('Reload'))
  await waitFor(() => expect(screen.queryByRole('alert')).toBeNull())
  expect((await badge('dev')).textContent).toBe('On for everyone')
})

test('search ignores responses that arrive out of order', async () => {
  const user = open()
  await badge('dev')
  const pending = {}
  api.listFlags.mockImplementation(({ search }) => new Promise((resolve) => (pending[search] = resolve)))
  const box = screen.getByRole('searchbox')
  await user.type(box, 'a')
  await waitFor(() => expect(pending.a).toBeDefined())
  await user.type(box, 'b')
  await waitFor(() => expect(pending.ab).toBeDefined())
  pending.ab({ items: [makeFlag('newer')], next_cursor: null })
  await screen.findByText('Name of newer')
  pending.a({ items: [makeFlag('older')], next_cursor: null })
  await new Promise((resolve) => setTimeout(resolve, 20))
  expect(screen.queryByText('Name of older')).toBeNull()
  expect(screen.queryByText('Name of newer')).not.toBeNull()
})

test('load more appends the next page', async () => {
  api.listFlags
    .mockResolvedValueOnce({ items: [makeFlag('one')], next_cursor: 'c1' })
    .mockResolvedValueOnce({ items: [makeFlag('two')], next_cursor: null })
  const user = open()
  await user.click(await screen.findByRole('button', { name: 'Load more' }))
  await screen.findByText('Name of two')
  expect(screen.queryByText('Name of one')).not.toBeNull()
  expect(api.listFlags).toHaveBeenLastCalledWith({ search: '', cursor: 'c1' })
  expect(screen.queryByRole('button', { name: 'Load more' })).toBeNull()
})

// --- details ---

test('tenant input is disabled while the state is on for everyone', async () => {
  const user = open('/flags/checkout')
  const staging = await card('staging')
  const input = staging.getByRole('textbox', { name: 'Add tenant IDs' })
  const remove = staging.getByRole('button', { name: 'Remove acme' })
  expect(input.matches(':disabled')).toBe(false)

  await user.selectOptions(staging.getByLabelText(/^State/), 'ON')
  expect(input.matches(':disabled')).toBe(true)
  expect(remove.matches(':disabled')).toBe(true)

  await user.selectOptions(staging.getByLabelText(/^State/), 'TARGETED')
  expect(input.matches(':disabled')).toBe(false)
})

test('tenants are added, removed and saved, including text not added yet', async () => {
  const user = open('/flags/checkout')
  const staging = await card('staging')
  await user.click(staging.getByRole('button', { name: 'Remove acme' }))
  const input = staging.getByRole('textbox', { name: 'Add tenant IDs' })
  await user.type(input, 'initech, globex{Enter}')
  await user.type(input, 'umbrella')
  await user.click(staging.getByRole('button', { name: 'Save' }))
  expect(api.changeState).toHaveBeenCalledWith('checkout', 'staging', {
    status: 'TARGETED',
    tenants: ['globex', 'initech', 'umbrella'],
    regions: [],
    version: 1,
  })
  await staging.findByText('Saved')
})

test('saving prod needs confirmation', async () => {
  const user = open('/flags/checkout')
  const prod = await card('prod')
  await user.selectOptions(prod.getByLabelText(/^State/), 'ON')
  await user.click(prod.getByRole('button', { name: 'Save' }))
  expect(api.changeState).not.toHaveBeenCalled()
  await user.click(button('Change prod'))
  expect(api.changeState).toHaveBeenCalledTimes(1)
})

test('a conflict keeps the input until the user reloads', async () => {
  const user = open('/flags/checkout')
  const dev = await card('dev')
  api.changeState.mockRejectedValueOnce(conflict())
  await user.type(dev.getByRole('textbox', { name: 'Add tenant IDs' }), 'mine{Enter}')
  await user.click(dev.getByRole('button', { name: 'Save' }))
  await dev.findByRole('alert')
  dev.getByText('mine')

  const fresh = makeFlag()
  fresh.environments.dev = state('TARGETED', ['theirs'], 5)
  api.getFlag.mockResolvedValue(fresh)
  await user.click(dev.getByRole('button', { name: 'Reload' }))
  await dev.findByText('theirs')
  expect(dev.queryByText('mine')).toBeNull()
  await user.click(dev.getByRole('button', { name: 'Save' }))
  expect(api.changeState.mock.lastCall[2].version).toBe(5)
})

// --- regions ---

const region = (view, name) => view.getByRole('checkbox', { name })
const checked = (view) => view.getAllByRole('checkbox').filter((box) => box.checked).map((box) => box.parentElement.textContent)

function openWith(env, environment) {
  const flag = makeFlag()
  flag.environments[env] = environment
  api.getFlag.mockResolvedValue(flag)
  return open('/flags/checkout')
}

test('regions are selected and saved', async () => {
  const user = openWith('staging', state('TARGETED', ['acme'], 1, ['us']))
  const staging = await card('staging')
  expect(checked(staging)).toEqual(['us'])
  await user.click(region(staging, 'eu'))
  await user.click(region(staging, 'il'))
  await user.click(region(staging, 'us'))
  await user.click(staging.getByRole('button', { name: 'Save' }))
  expect(api.changeState).toHaveBeenCalledWith('checkout', 'staging', {
    status: 'TARGETED',
    tenants: ['acme'],
    regions: ['eu', 'il'],
    version: 1,
  })
  await staging.findByText('Saved')
  expect(checked(staging)).toEqual(['eu', 'il'])
  staging.getByText('Targeted (1 tenant, eu, il)')
})

test('the warning needs both lists to be empty', async () => {
  const user = openWith('dev', state('TARGETED'))
  const dev = await card('dev')
  const warning = () => dev.queryByText(/off for everyone/)
  expect(warning()).not.toBeNull()
  dev.getByText('Targeted (nobody)')
  await user.click(region(dev, 'eu'))
  expect(warning()).toBeNull()
  await user.click(region(dev, 'eu'))
  expect(warning()).not.toBeNull()
  await user.type(dev.getByRole('textbox', { name: 'Add tenant IDs' }), 'acme')
  expect(warning()).toBeNull()
  await user.selectOptions(dev.getByLabelText(/^State/), 'OFF')
  dev.getByText(/The lists are kept/)
})

test('regions are disabled while on for everyone, and stay selected', async () => {
  const user = openWith('staging', state('TARGETED', [], 1, ['eu']))
  const staging = await card('staging')
  await user.selectOptions(staging.getByLabelText(/^State/), 'ON')
  expect(region(staging, 'eu').matches(':disabled')).toBe(true)
  await user.click(staging.getByRole('button', { name: 'Save' }))
  expect(api.changeState.mock.lastCall[2]).toMatchObject({ status: 'ON', regions: ['eu'] })
  await user.selectOptions(staging.getByLabelText(/^State/), 'TARGETED')
  expect(region(staging, 'eu').matches(':disabled')).toBe(false)
  expect(checked(staging)).toEqual(['eu'])
})

test.each([
  ['product_user', state('OFF'), true],
  ['developer', state('TARGETED', ['acme']), true],
  ['developer', state('OFF'), false],
  ['manager', state('TARGETED', ['acme']), false],
])('regions in prod for a %s', async (role, environment, disabled) => {
  signedInAs(role)
  openWith('prod', environment)
  expect(region(await card('prod'), 'eu').matches(':disabled')).toBe(disabled)
})

test('reloading after a conflict resets regions', async () => {
  const user = open('/flags/checkout')
  const dev = await card('dev')
  api.changeState.mockRejectedValueOnce(conflict())
  await user.click(region(dev, 'us'))
  await user.click(dev.getByRole('button', { name: 'Save' }))
  await dev.findByRole('alert')
  expect(checked(dev)).toEqual(['us'])
  const fresh = makeFlag()
  fresh.environments.dev = state('TARGETED', [], 5, ['il'])
  api.getFlag.mockResolvedValue(fresh)
  await user.click(dev.getByRole('button', { name: 'Reload' }))
  await waitFor(() => expect(checked(dev)).toEqual(['il']))
})

test('confirming prod shows tenants and regions', async () => {
  const user = openWith('prod', state('TARGETED', ['acme'], 1, ['eu', 'us']))
  const prod = await card('prod')
  await user.click(prod.getByRole('button', { name: 'Save' }))
  const dialog = within(screen.getByRole('dialog'))
  dialog.getByText('Tenants: 1')
  dialog.getByText('Regions: eu, us')
})

test('the list makes no claim about regions it does not know', async () => {
  const listed = makeFlag()
  for (const env of ['dev', 'staging', 'prod']) delete listed.environments[env].regions
  listed.environments.dev = { status: 'TARGETED', tenant_count: 0, version: 1 }
  api.listFlags.mockResolvedValue({ items: [listed], next_cursor: null })
  const user = open()
  expect((await badge('dev')).textContent).toBe('Targeted')
  expect((await badge('staging')).textContent).toBe('Targeted (2 tenants)')
  await user.click(await badge('prod'))
  await user.click(button('Targeted'))
  const dialog = within(screen.getByRole('dialog'))
  dialog.getByText('Any regions saved for this flag also apply.')
  expect(dialog.queryByText(/none/)).toBeNull()
})

// --- lifecycle ---

test('create opens the new flag', async () => {
  api.createFlag.mockResolvedValue(makeFlag())
  const user = open('/flags/new')
  await user.type(await screen.findByLabelText(/^Key/), 'checkout')
  await user.type(screen.getByLabelText('Name'), 'Checkout')
  await user.click(button('Create flag'))
  await card('dev')
  expect(api.createFlag).toHaveBeenCalledWith({ key: 'checkout', name: 'Checkout', description: '', owner: '' })
})

test('edit sends the version and shows the new values', async () => {
  api.editFlag.mockResolvedValue({ ...makeFlag(), name: 'Renamed', version: 2 })
  const user = open('/flags/checkout')
  await user.click(await screen.findByRole('button', { name: 'Edit' }))
  await user.clear(screen.getByLabelText('Name'))
  await user.type(screen.getByLabelText('Name'), 'Renamed')
  await user.click(button('Save details'))
  await screen.findByText('Renamed')
  expect(api.editFlag).toHaveBeenCalledWith('checkout', {
    name: 'Renamed',
    description: '',
    owner: 'payments',
    version: 1,
  })
})

test('delete requires typing the key and hides the flag from the list', async () => {
  api.deleteFlag.mockResolvedValue(null)
  const user = open('/flags/checkout')
  await user.click(await screen.findByRole('button', { name: 'Delete' }))
  const dialog = within(screen.getByRole('dialog'))
  const confirm = dialog.getByRole('button', { name: 'Delete' })
  await user.type(dialog.getByRole('textbox'), 'check')
  expect(confirm.disabled).toBe(true)
  await user.type(dialog.getByRole('textbox'), 'out')
  await user.click(confirm)
  await screen.findByText('There are no flags yet.')
})

test('delete shows why it was refused', async () => {
  api.deleteFlag.mockRejectedValue(new api.ApiError(409, 'FLAG_ENABLED_IN_PROD', 'Turn it off in prod first.'))
  const user = open('/flags/checkout')
  await user.click(await screen.findByRole('button', { name: 'Delete' }))
  const dialog = within(screen.getByRole('dialog'))
  await user.type(dialog.getByRole('textbox'), 'checkout')
  await user.click(dialog.getByRole('button', { name: 'Delete' }))
  await dialog.findByText('Turn it off in prod first.')
})

// --- roles ---

const optionStates = (select) => Object.fromEntries([...select.options].map((o) => [o.value, !o.disabled]))

test('a product user can only look', async () => {
  signedInAs('product_user')
  open()
  await screen.findByText('Name of checkout')
  expect(screen.queryByRole('link', { name: '+ Create flag' })).toBeNull()
  expect(screen.getAllByRole('button').map((b) => b.textContent)).toEqual(['Sign out'])
})

test('a product user sees read-only details', async () => {
  signedInAs('product_user')
  open('/flags/checkout')
  for (const env of ['dev', 'staging', 'prod']) {
    const view = await card(env)
    expect(view.getByLabelText(/^State/).disabled).toBe(true)
    expect(view.getByRole('textbox').matches(':disabled')).toBe(true)
    expect(view.queryByRole('button', { name: 'Save' })).toBeNull()
  }
  expect(screen.queryByRole('button', { name: 'Edit' })).toBeNull()
  expect(screen.queryByRole('button', { name: 'Delete' })).toBeNull()
})

test('a developer can change dev but not turn prod on', async () => {
  signedInAs('developer')
  open('/flags/checkout')
  const dev = await card('dev')
  expect(optionStates(dev.getByLabelText(/^State/))).toEqual({ OFF: true, ON: true, TARGETED: true })
  const prod = await card('prod')
  expect(optionStates(prod.getByLabelText(/^State/))).toEqual({ OFF: true, ON: false, TARGETED: false })
  prod.getByText(/Only a manager can turn this on/)
  screen.getByRole('button', { name: 'Edit' })
})

test('a developer can turn prod off from the list', async () => {
  signedInAs('developer')
  const live = makeFlag()
  live.environments.prod = state('ON')
  api.listFlags.mockResolvedValue({ items: [live], next_cursor: null })
  const user = open()
  await user.click(await badge('prod'))
  expect(screen.queryByRole('button', { name: 'Targeted' })).toBeNull()
  await user.click(button('Off'))
  await user.click(button('Change prod'))
  expect(api.changeState).toHaveBeenCalledWith('checkout', 'prod', { status: 'OFF', version: 1 })
})

test('a manager can change every environment, but not the flag itself', async () => {
  signedInAs('manager')
  open('/flags/checkout')
  const dev = await card('dev')
  dev.getByRole('button', { name: 'Save' })
  expect(optionStates(dev.getByLabelText(/^State/))).toEqual({ OFF: true, ON: true, TARGETED: true })
  const prod = await card('prod')
  expect(optionStates(prod.getByLabelText(/^State/))).toEqual({ OFF: true, ON: true, TARGETED: true })
  expect(screen.queryByRole('button', { name: 'Edit' })).toBeNull()
})

test('a manager cannot open the create form', async () => {
  signedInAs('manager')
  open('/flags/new')
  await screen.findByText('Only a developer can create flags.')
})

test('visitors are sent to sign in', async () => {
  api.getMe.mockRejectedValue(new api.ApiError(401, 'UNAUTHENTICATED', 'Sign in.'))
  open()
  await waitFor(() => expect(api.goToSignIn).toHaveBeenCalled())
  expect(api.listFlags).not.toHaveBeenCalled()
})

test('an expired session offers to sign in again and keeps the input', async () => {
  const user = open('/flags/checkout')
  const dev = await card('dev')
  api.changeState.mockRejectedValueOnce(new api.ApiError(401, 'UNAUTHENTICATED', 'Sign in.'))
  await user.type(dev.getByRole('textbox', { name: 'Add tenant IDs' }), 'mine{Enter}')
  await user.click(dev.getByRole('button', { name: 'Save' }))
  await dev.findByText('Your session has expired.')
  dev.getByText('mine')
  dev.getByRole('button', { name: 'Sign in again' })
})

// --- history ---

const entry = (id, change) => ({
  id,
  timestamp: '2026-12-24T10:00:00.000000Z',
  actor: 'dana',
  action: 'STATE_CHANGED',
  env: 'staging',
  before: { status: 'TARGETED', regions: [] },
  after: { status: 'ON', regions: ['eu'] },
  tenants_added: [],
  tenants_removed: [],
  ...change,
})

test('history is loaded on demand and older entries can be added', async () => {
  api.getHistory
    .mockResolvedValueOnce({ items: [entry('2', { tenants_removed: ['acme'] })], next_cursor: 'c1' })
    .mockResolvedValueOnce({
      items: [entry('1', { action: 'FLAG_UPDATED', env: null, before: { name: 'Old' }, after: { name: 'New' } })],
      next_cursor: null,
    })
  const user = open('/flags/checkout')
  await user.click(await screen.findByRole('button', { name: 'Show history' }))
  await screen.findByText('State: Targeted → On for everyone')
  screen.getByText('Regions: none → eu')
  screen.getByText('Tenants removed: acme')
  await user.click(button('Load older'))
  await screen.findByText('name: “Old” → “New”')
  screen.getByText('Regions: none → eu')
  expect(api.getHistory).toHaveBeenLastCalledWith('checkout', 'c1')
})

test('a deleted flag still shows its history', async () => {
  api.getFlag.mockRejectedValue(new api.ApiError(404, 'FLAG_NOT_FOUND', 'This flag does not exist.'))
  const state = { status: 'OFF', regions: [] }
  api.getHistory.mockResolvedValue({
    items: [
      entry('1', { action: 'FLAG_DELETED', env: null, after: null, before: { name: 'Gone', environments: { dev: state } } }),
    ],
    next_cursor: null,
  })
  const user = open('/flags/checkout')
  await user.click(await screen.findByRole('button', { name: 'Show history' }))
  await screen.findByText('Name: Gone')
  screen.getByText('dev: Off')
})

// --- environments and regions ---

test('a manager adds an environment and a region, and they are used at once', async () => {
  api.addSetting
    .mockResolvedValueOnce(settings(['qa']))
    .mockResolvedValueOnce(settings(['qa'], ['ap']))
  const flag = makeFlag()
  flag.environments.qa = state('OFF')
  api.getFlag.mockResolvedValue(flag)
  api.listFlags.mockResolvedValue({ items: [flag], next_cursor: null })
  const user = open('/settings')
  await user.type(await screen.findByLabelText('New environment'), 'qa')
  await user.click(within(screen.getByRole('form', { name: 'Environments' })).getByRole('button', { name: 'Add' }))
  await user.type(screen.getByLabelText('New region'), 'ap')
  await user.click(within(screen.getByRole('form', { name: 'Regions' })).getByRole('button', { name: 'Add' }))
  expect(api.addSetting.mock.calls).toEqual([
    ['environments', 'qa'],
    ['regions', 'ap'],
  ])

  await user.click(screen.getByRole('link', { name: 'Feature flags' }))
  await user.click(await screen.findByRole('link', { name: 'Name of checkout' }))
  region(await card('qa'), 'ap')
})

test('a refused name is explained and kept', async () => {
  api.addSetting.mockRejectedValue(new api.ApiError(409, 'ALREADY_EXISTS', 'This region already exists.'))
  const user = open('/settings')
  const input = await screen.findByLabelText('New region')
  await user.type(input, 'eu')
  await user.click(within(screen.getByRole('form', { name: 'Regions' })).getByRole('button', { name: 'Add' }))
  await screen.findByText('This region already exists.')
  expect(input.value).toBe('eu')
})

test('only a manager is offered the settings', async () => {
  signedInAs('developer')
  open('/settings')
  await screen.findByText('Only a manager can manage environments and regions.')
  expect(screen.queryByRole('link', { name: 'Environments and regions' })).toBeNull()
})

test('a selected region that is not in the loaded list is not dropped', async () => {
  const user = openWith('dev', state('TARGETED', [], 1, ['ap']))
  const dev = await card('dev')
  await user.click(region(dev, 'eu'))
  await user.click(dev.getByRole('button', { name: 'Save' }))
  expect(api.changeState.mock.lastCall[2].regions).toEqual(['ap', 'eu'])
})

test('deleting an environment needs its name typed', async () => {
  api.getSettings.mockResolvedValue(settings(['qa']))
  api.deleteSetting.mockResolvedValue(settings())
  const user = open('/settings')
  await user.click(await screen.findByRole('button', { name: 'Delete qa' }))
  const dialog = within(screen.getByRole('dialog'))
  const confirm = dialog.getByRole('button', { name: 'Delete' })
  expect(confirm.disabled).toBe(true)
  await user.type(dialog.getByRole('textbox'), 'qa')
  await user.click(confirm)
  expect(api.deleteSetting).toHaveBeenCalledWith('environments', 'qa')
  await waitFor(() => expect(screen.queryByRole('button', { name: 'Delete qa' })).toBeNull())
})

test('deleting prod warns that nothing else is protected', async () => {
  const user = open('/settings')
  await user.click(await screen.findByRole('button', { name: 'Delete prod' }))
  within(screen.getByRole('dialog')).getByText(/only protected environment/)
})

test('a manager can delete a built-in region', async () => {
  api.deleteSetting.mockResolvedValue({ ...settings(), regions: ['il', 'us'] })
  const user = open('/settings')
  await user.click(await screen.findByRole('button', { name: 'Delete eu' }))
  const dialog = within(screen.getByRole('dialog'))
  dialog.getByText(/removed from every flag/)
  await user.type(dialog.getByRole('textbox'), 'eu')
  await user.click(dialog.getByRole('button', { name: 'Delete' }))
  expect(api.deleteSetting).toHaveBeenCalledWith('regions', 'eu')
  await waitFor(() => expect(screen.queryByRole('button', { name: 'Delete eu' })).toBeNull())
})
