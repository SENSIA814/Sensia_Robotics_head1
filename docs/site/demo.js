"use strict";

const pan = document.querySelector("#pan");
const tilt = document.querySelector("#tilt");
const signed = value => `${value < 0 ? "−" : "+"}${Math.abs(value).toFixed(2)}`;
function updateDemo() {
  const p = Number(pan.value);
  const t = Number(tilt.value);
  document.querySelector("#pan-value").textContent = signed(p);
  document.querySelector("#tilt-value").textContent = signed(t);
  document.querySelector("#move-example").textContent = `gimbal.move(pan=${p.toFixed(2)}, tilt=${t.toFixed(2)})`;
  pan.setAttribute("aria-valuetext", `水平轴 ${p.toFixed(2)}，归一化行程`);
  tilt.setAttribute("aria-valuetext", `俯仰轴 ${t.toFixed(2)}，归一化行程`);
}
for (const input of [pan, tilt]) input.addEventListener("input", updateDemo);
document.querySelector("#reset-zero").addEventListener("click", () => {
  pan.value = "0";
  tilt.value = "0";
  updateDemo();
  document.querySelector("#demo-status").textContent = "演示的水平和俯仰值均已归零，未发送任何硬件指令。";
});
updateDemo();

document.querySelector("#copy-start").addEventListener("click", async () => {
  const command = document.querySelector("#start-command").textContent;
  const status = document.querySelector("#copy-status");
  try {
    if (navigator.clipboard && window.isSecureContext) {
      await navigator.clipboard.writeText(command);
    } else {
      const temporary = document.createElement("textarea");
      temporary.value = command;
      temporary.style.position = "fixed";
      temporary.style.opacity = "0";
      document.body.append(temporary);
      temporary.select();
      const copied = document.execCommand("copy");
      temporary.remove();
      if (!copied) throw new Error("Copy unavailable");
    }
    status.textContent = "命令已复制。";
  } catch {
    status.textContent = "浏览器未允许复制，请选中上方命令手动复制。";
  }
});
