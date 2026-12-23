import { cleanup, configure } from '@testing-library/react'
import { afterEach } from 'vitest'

afterEach(cleanup)

// The first render can take over a second (the default) on a busy machine.
configure({ asyncUtilTimeout: 5000 })

// jsdom may not implement modal dialogs.
HTMLDialogElement.prototype.showModal ??= function () {
  this.open = true
}
HTMLDialogElement.prototype.close ??= function () {
  this.open = false
}
