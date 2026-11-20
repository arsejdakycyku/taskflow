
function addTask() {
    const input = document.getElementById("taskInput");
    const taskText = input.value.trim();

    if (taskText === "") {
        alert("Please enter a task!");
        return;
    }

    const taskList = document.getElementById("taskList");

    const li = document.createElement("li");
    li.textContent = taskText;

    li.style.padding = "12px";
    li.style.marginTop = "10px";
    li.style.background = "#f4f6fb";
    li.style.borderRadius = "8px";

    taskList.appendChild(li);

    input.value = "";
}
