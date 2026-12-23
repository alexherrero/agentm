package update

import "errors"

// lock is never reached: hostTarget refuses first. No release installs here.
func (u *updater) lock() (free func(), err error) {
	return nil, errors.New("no release package for windows")
}
