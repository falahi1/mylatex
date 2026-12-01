import type { ComponentPropsWithRef } from "react";
import styles from "./Button.module.css";

interface ButtonProps extends ComponentPropsWithRef<"button"> {
  variant?: "primary" | "default" | "danger" | "ghost";
  size?: "sm" | "md";
}

export function Button({ variant = "default", size = "md", type = "button", className, ...rest }: ButtonProps) {
  const cls = [styles.button, styles[variant], styles[size], className].filter(Boolean).join(" ");
  return <button type={type} className={cls} {...rest} />;
}
