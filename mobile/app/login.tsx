// Epic Home + Login. Honors a safe same-origin ?next= after signing in (web room links).
import { EpicHomeLogin, safeNext } from "../src/EpicHomeLogin";

export { safeNext };

export default function Login() {
  return <EpicHomeLogin initialMode="signin" />;
}
