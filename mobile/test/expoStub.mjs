function callable() { return proxy; }
const proxy = new Proxy(callable, {
  get(_target, prop) {
    if (prop === "then") return undefined;
    return proxy;
  },
  apply() { return proxy; },
  construct() { return proxy; },
});

const names = [
  "StatusBar", "activateKeepAwakeAsync", "deactivateKeepAwake", "useFonts",
  "File", "Directory", "Paths", "FileMode", "NativeModule", "EventEmitter",
  "SharedObject", "SharedRef", "requireOptionalNativeModule", "UnavailabilityError", "uuid",
  "getItemAsync", "setItemAsync", "deleteItemAsync",
  "default",
];
const exports = Object.fromEntries(names.map((name) => [name, name === "StatusBar" ? function StatusBar() { return null; } : proxy]));
export const StatusBar = exports.StatusBar;
export const activateKeepAwakeAsync = proxy;
export const deactivateKeepAwake = proxy;
export const useFonts = () => [true, null];
export const File = proxy;
export const Directory = proxy;
export const Paths = proxy;
export const FileMode = proxy;
export const NativeModule = proxy;
export const EventEmitter = proxy;
export const SharedObject = proxy;
export const SharedRef = proxy;
export const requireOptionalNativeModule = proxy;
export const UnavailabilityError = proxy;
export const uuid = proxy;
export const getItemAsync = proxy;
export const setItemAsync = proxy;
export const deleteItemAsync = proxy;
export default proxy;
