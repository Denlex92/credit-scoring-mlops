const example = {
  LIMIT_BAL: 50000, SEX: 2, EDUCATION: 2, MARRIAGE: 1, AGE: 35,
  PAY_0: 2, PAY_2: 2, PAY_3: 0, PAY_4: 0, PAY_5: 0, PAY_6: 0,
  BILL_AMT1: 46990, BILL_AMT2: 48233, BILL_AMT3: 49291,
  BILL_AMT4: 28314, BILL_AMT5: 28959, BILL_AMT6: 29547,
  PAY_AMT1: 2000, PAY_AMT2: 2019, PAY_AMT3: 1200,
  PAY_AMT4: 1100, PAY_AMT5: 1069, PAY_AMT6: 1000,
};
// A random per-browser ID makes the experiment sticky without using financial features.
const subject = localStorage.getItem("demoSubject") || Array.from(crypto.getRandomValues(new Uint32Array(4))).join("-");
localStorage.setItem("demoSubject", subject);
const form = document.querySelector("form");
const input = document.querySelector("#features");
input.value = JSON.stringify(example, null, 2);
const result = document.querySelector("#result");
const submit = form.querySelector("[type=submit]");
const percent = new Intl.NumberFormat("ru", {style: "percent", maximumFractionDigits: 1});
document.querySelector("#example").addEventListener("click", () => {
  input.value = JSON.stringify(example, null, 2);
  input.focus();
});
form.addEventListener("submit", async (event) => {
  event.preventDefault();
  let body;
  try {
    body = JSON.parse(input.value);
  } catch {
    result.textContent = "Проверьте синтаксис JSON.";
    return;
  }
  submit.disabled = true;
  result.textContent = "Выполняется расчёт…";
  try {
    const response = await fetch("/predict", {
      method: "POST", headers: {"Content-Type": "application/json", "X-Experiment-Subject": subject}, body: JSON.stringify(body),
    });
    if (!response.ok) {
      throw new Error(response.status === 422 ? "Проверьте названия и значения признаков." : "Модель временно недоступна.");
    }
    const score = await response.json();
    result.textContent = `Вероятность дефолта — ${percent.format(score.default_probability)}. Порог — ${percent.format(score.threshold)}. Вариант — ${response.headers.get("X-Model-Variant") === "treatment" ? "INT8" : "FP32"}.`;
  } catch (error) {
    result.textContent = error instanceof TypeError ? "Не удалось связаться с сервисом." : error.message;
  } finally {
    submit.disabled = false;
  }
});
