import { expect, test, vi } from "vitest";
import { useState } from "react";
import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { Dialog } from "./Dialog";

function Harness({ onClose }: { onClose?: () => void }) {
  const [open, setOpen] = useState(false);
  return (
    <>
      <button onClick={() => setOpen(true)}>Opener</button>
      <Dialog
        title="Sample"
        open={open}
        onClose={() => {
          onClose?.();
          setOpen(false);
        }}
        footer={<button>Confirm</button>}
      >
        <input aria-label="Field" />
      </Dialog>
    </>
  );
}

test("dialog: traps focus, Esc closes, focus returns to opener", async () => {
  const user = userEvent.setup();
  const onClose = vi.fn();
  render(<Harness onClose={onClose} />);
  const opener = screen.getByRole("button", { name: "Opener" });
  await user.click(opener);

  const dialog = screen.getByRole("dialog", { name: "Sample" });
  expect(dialog).toHaveAttribute("aria-modal", "true");
  expect(screen.getByLabelText("Field")).toHaveFocus();

  await user.tab();
  expect(screen.getByRole("button", { name: "Confirm" })).toHaveFocus();
  await user.tab();
  expect(screen.getByRole("button", { name: "Close" })).toHaveFocus();
  await user.tab({ shift: true });
  expect(screen.getByRole("button", { name: "Confirm" })).toHaveFocus();

  await user.keyboard("{Escape}");
  expect(onClose).toHaveBeenCalledTimes(1);
  expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
  expect(opener).toHaveFocus();
});

test("dialog: closable false hides Close and ignores Esc", async () => {
  const user = userEvent.setup();
  const onClose = vi.fn();
  render(
    <Dialog title="Busy" open onClose={onClose} closable={false} footer={<button>Wait</button>}>
      <p>Working</p>
    </Dialog>,
  );
  expect(screen.queryByRole("button", { name: "Close" })).not.toBeInTheDocument();
  await user.keyboard("{Escape}");
  expect(onClose).not.toHaveBeenCalled();
  expect(screen.getByRole("dialog", { name: "Busy" })).toBeInTheDocument();
});

test("dialog: the close button closes it", async () => {
  const user = userEvent.setup();
  render(<Harness />);
  await user.click(screen.getByRole("button", { name: "Opener" }));
  await user.click(screen.getByRole("button", { name: "Close" }));
  expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
});
