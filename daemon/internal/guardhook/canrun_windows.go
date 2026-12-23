package guardhook

// canRun: on Windows a .sh file always goes to bash.
func canRun(string) bool { return false }
