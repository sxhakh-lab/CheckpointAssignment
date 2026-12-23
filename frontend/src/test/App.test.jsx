import { render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter } from 'react-router-dom'
import { beforeEach, expect, test, vi } from 'vitest'
import * as api from '../api.js'
import App from '../App.jsx'

vi.mock('../api.js', async (original) => ({
  ...(await original()),
  getMe: vi.fn(),
  goToSignIn: vi.fn(),
  signOut: vi.fn(),
  listFlags: vi.fn(),
  getFlag: vi.fn(),
  createFlag: vi.fn(),
  editFlag: vi.fn(),
  deleteFlag: vi.fn(),
  changeState: vi.fn(),
}))

const state = (status, tenants = [], version = 1) => ({
  status,
  tenants,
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

const conflict = () =>
  new api.ApiError(409, 'VERSION_CONFLICT', 'This environment was changed by someone else.', {
    current_version: 5,
  })

const signedInAs = (...roles) =>
  api.getMe.mockResolvedValue({ username: 'dana', name: 'Dana', roles })

beforeEach(() => {
  vi.resetAllMocks()
  signedInAs('manager', 'developer')
  api.listFlags.mockResolvedValue({ items: [makeFlag()], next_cursor: null })
  api.getFlag.mockResolvedValue(makeFlag())
  api.changeState.mockImplementation(async (_key, _env, change) =>
    state(change.status, change.tenants ?? ['acme'], change.version + 1),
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
  await user.click(button('Specific tenants')) // reuses the stored list
  await user.click(button('Change prod'))
  expect(api.changeState).toHaveBeenCalledWith('checkout', 'prod', { status: 'TARGETED', version: 1 })
})

test('quick change to specific tenants without a list opens the details', async () => {
  const user = open()
  await user.click(await badge('dev'))
  await user.click(button('Specific tenants'))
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
  expect(screen.queryByRole('link', { name: 'New flag' })).toBeNull()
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
  expect(screen.queryByRole('button', { name: 'Specific tenants' })).toBeNull()
  await user.click(button('Off'))
  await user.click(button('Change prod'))
  expect(api.changeState).toHaveBeenCalledWith('checkout', 'prod', { status: 'OFF', version: 1 })
})

test('a manager can change prod only', async () => {
  signedInAs('manager')
  open('/flags/checkout')
  const dev = await card('dev')
  expect(dev.queryByRole('button', { name: 'Save' })).toBeNull()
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
