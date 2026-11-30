# Healthcare Claims Denial Prediction System - Streamlit Frontend

A comprehensive web-based interface for managing and predicting healthcare claim denials using machine learning.

## Features

### 🏠 Dashboard
- **Real-time metrics** - Total claims, denial rates, carrier statistics
- **Visual analytics** - Denial category distribution, carrier breakdown
- **Financial overview** - Claim amounts, denied amounts, trends

### 📊 Data Management
- **Upload data** - Support for CSV and Excel files
- **View data** - Filter and browse claims with advanced filtering
- **Manage database** - Clear data, reset database, view statistics

### 🎯 Model Training
- **Train ML models** - Train ensemble models for denial prediction
- **Configuration** - Customize training parameters
- **Model management** - View, backup, and delete trained models
- **Real-time logs** - Monitor training progress

### 🔮 Make Predictions
- **Batch predictions** - Upload file for batch processing
- **Manual entry** - Enter single claim details for immediate prediction
- **Results visualization** - Charts and statistics
- **Export results** - Download as CSV or Excel
- **Prediction history** - View past predictions

### 📈 Analytics & Reports
- **Model performance** - View training metrics and statistics
- **Feature importance** - Understand predictive factors
- **Generate reports** - Training summaries, trend analysis
- **Export reports** - Download analytical reports

### 💾 Database Statistics
- **Comprehensive stats** - Total claims, subscribers, carriers, providers
- **Denial analytics** - Status distribution, category breakdown
- **Geographic insights** - State-wise claim distribution
- **Financial metrics** - Claimed, allowed, paid, and denied amounts

### ⚙️ Settings
- **Display preferences** - Customize UI and charts
- **Model configuration** - Configure ML parameters
- **System information** - View app info and directory structure

## Installation

### 1. Install Dependencies

```bash
# Make sure you're in the virtual environment
.venv\Scripts\activate  # Windows
source .venv/bin/activate  # Linux/Mac

# Install Streamlit and dependencies
pip install -r requirements_streamlit.txt
```

### 2. Verify Installation

```bash
streamlit --version
```

## Running the Application

### Start the Streamlit App

```bash
# From the src directory
cd C:\Users\chathurangad\SGH_ALL_PROJECTS\TEST_ALL\MSC\src

# Run Streamlit
streamlit run streamlit_app.py
```

The application will open in your default web browser at `http://localhost:8501`

### Alternative Port

If port 8501 is already in use:

```bash
streamlit run streamlit_app.py --server.port 8502
```

## Usage Workflow

### First Time Setup

1. **Start the application**
   ```bash
   streamlit run streamlit_app.py
   ```

2. **Upload data** (Data Management page)
   - Go to "📊 Data Management" → "📤 Upload Data"
   - Upload your claims CSV or Excel file
   - Check "Initialize Database" if first time
   - Click "🚀 Load Data"

3. **Train models** (Model Training page)
   - Go to "🎯 Model Training" → "🚀 Train Models"
   - Check "Skip Data Loading" (data already loaded)
   - Click "🚀 Start Training"
   - Wait for training to complete (~30-45 minutes)

4. **Make predictions** (Predictions page)
   - Go to "🔮 Make Predictions"
   - Upload new claims file or enter manually
   - Click "🔮 Make Predictions"
   - View and download results

### Daily Usage

1. **Check Dashboard** - View key metrics and trends
2. **Upload new claims** - Data Management page
3. **Make predictions** - Predictions page
4. **View analytics** - Analytics & Reports page
5. **Monitor database** - Database Statistics page

## Features in Detail

### Dashboard
- Visual overview of system performance
- Key performance indicators (KPIs)
- Top denial categories
- Carrier distribution
- Financial metrics

### Data Management
**Upload Tab:**
- Supports CSV, XLSX, XLS formats
- Preview data before loading
- Column information display
- Automatic column mapping

**View Tab:**
- Filter by carrier, category
- Paginated data view
- Export filtered data to CSV

**Manage Tab:**
- Clear all claims
- Reset database
- View database statistics

### Model Training
**Training Tab:**
- Configure training parameters
- Real-time progress monitoring
- Detailed logs
- Success/failure notifications

**Model Management Tab:**
- View all model files
- File size and modification time
- Backup models
- Delete models

### Predictions
**Batch Upload:**
- Upload file with multiple claims
- View prediction results
- Category distribution charts
- Download results (CSV/Excel)

**Manual Entry:**
- Fill form with claim details
- Get instant prediction
- View confidence scores

**History:**
- View past predictions
- Re-download previous results

### Analytics
**Performance Metrics:**
- Training statistics
- Data quality metrics
- Feature distributions

**Feature Importance:**
- Top predictive features
- Visual importance scores

**Reports:**
- Training summaries
- Denial trends
- Carrier performance
- Financial impact

### Database Statistics
- Comprehensive database metrics
- Visual charts and graphs
- State-wise distribution
- Financial breakdowns

### Settings
**Display:**
- Rows per page
- Decimal places
- Chart height and colors

**Model:**
- Preprocessing parameters
- Clustering settings
- Classification models
- Ensemble methods
- Prediction thresholds

**System:**
- Application information
- Directory structure
- Database details
- Export configuration

## Keyboard Shortcuts

- **Ctrl + S** - Take screenshot
- **Ctrl + R** - Rerun app
- **Ctrl + K** - Clear cache
- **?** - Show keyboard shortcuts

## Troubleshooting

### App won't start
```bash
# Check if port is available
netstat -ano | findstr :8501

# Use different port
streamlit run streamlit_app.py --server.port 8502
```

### Import errors
```bash
# Reinstall dependencies
pip install -r requirements.txt
pip install -r requirements_streamlit.txt
```

### Database errors
- Check if `data/claims_database.db` exists
- Reset database from Data Management page
- Reload data

### Model not found errors
- Train models first in Model Training page
- Check `data/models/` directory exists

## Tips

1. **First time users**: Follow the "First Time Setup" workflow
2. **Regular users**: Use Dashboard for quick overview
3. **Large datasets**: Use batch predictions, not manual entry
4. **Model updates**: Retrain when new data added
5. **Performance**: Close unused browser tabs for better performance

## Configuration

### Custom Port
Edit `.streamlit/config.toml`:
```toml
[server]
port = 8502
```

### Theme
Go to Settings (⋮) → Settings → Theme to customize appearance

### Performance
```toml
[server]
maxUploadSize = 200
[runner]
maxMessageSize = 200
```

## Advanced Features

### Caching
Streamlit automatically caches data and model loading for better performance.

### Session State
User preferences and selections persist during session.

### Auto-reload
Code changes trigger automatic reload (development mode).

## Security Notes

- Database credentials should be in `.env` file
- Don't commit sensitive data
- Use appropriate access controls in production

## Support

For issues or questions:
1. Check logs in `logs/` directory
2. Review error messages in app
3. Refer to README.md for CLI usage
4. Check database statistics page

## Version History

**v1.0.0** (2026-01-22)
- Initial release
- Full CRUD operations
- ML model training
- Batch predictions
- Analytics and reporting

## License

Academic use - University of Moratuwa, CS5902

## Credits

Developed by: Dasanayaka D.G.B.M.H.C.
Institution: University of Moratuwa
Course: CS5902 - Research Seminar
