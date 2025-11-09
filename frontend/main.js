// Handle file upload button click
document.getElementById("uploadBtn").addEventListener("click", () => {
    const fileInput = document.getElementById("csvFile");
    if (fileInput.files.length === 0) {
        alert("Please select a CSV file to upload");
        return;
    }
    const file = fileInput.files[0];
    uploadFile(file);
});

// Upload CSV
async function uploadFile(file) {
    const formData = new FormData();
    formData.append("file", file);

    try {
        const response = await fetch("/api/predictions/upload", {
            method: "POST",
            body: formData
        });

        if (!response.ok) {
            const errorText = await response.text();
            alert("Failed to upload CSV: " + errorText);
            return;
        }

        const data = await response.json();
        displayDashboard(data.predictions);

    } catch (err) {
        console.error("Error uploading CSV:", err);
        alert("Error uploading CSV. Check console for details.");
    }
}

// Display dashboard
function displayDashboard(predictions) {
    const table = document.getElementById("dashboardTable");
    const tbody = table.querySelector("tbody");
    tbody.innerHTML = ""; // Clear previous rows

    predictions.forEach(pred => {
        const row = document.createElement("tr");
        row.innerHTML = `
            <td>${pred.medicine_name}</td>
            <td>${pred.predicted_demand}</td>
            <td>${pred.reorder_level}</td>
            <td>${pred.current_stock}</td>
            <td>${pred.stock_status}</td>
            <td>${pred.prediction_date || "N/A"}</td>
        `;
        tbody.appendChild(row);
    });
}
