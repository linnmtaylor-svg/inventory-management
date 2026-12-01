<template>
  <div class="restocking">
    <div class="page-header">
      <h2>{{ t('restocking.title') }}</h2>
      <p>{{ t('restocking.description') }}</p>
    </div>

    <div v-if="loading" class="loading">{{ t('common.loading') }}</div>
    <div v-else-if="error" class="error">{{ error }}</div>
    <div v-else>
      <div class="card">
        <div class="card-header">
          <h3 class="card-title">{{ t('restocking.budget') }}</h3>
        </div>
        <div class="budget-row">
          <input
            v-model.number="budget"
            type="range"
            min="0"
            :max="maxBudget"
            step="100"
            class="budget-slider"
            :aria-label="t('restocking.budget')"
          />
          <div class="budget-amount">{{ formatCurrency(budget) }}</div>
        </div>
        <div class="budget-range">
          <span>{{ formatCurrency(0) }}</span>
          <span>{{ formatCurrency(maxBudget) }}</span>
        </div>
      </div>

      <div class="stats-grid">
        <div class="stat-card">
          <div class="stat-label">{{ t('restocking.summary.orderTotal') }}</div>
          <div class="stat-value">{{ formatCurrency(totalCost) }}</div>
          <div class="stat-note">{{ t('restocking.summary.ofBudget', { budget: formatCurrency(budget) }) }}</div>
        </div>
        <div class="stat-card success">
          <div class="stat-label">{{ t('restocking.summary.remainingBudget') }}</div>
          <div class="stat-value">{{ formatCurrency(remainingBudget) }}</div>
        </div>
        <div class="stat-card info">
          <div class="stat-label">{{ t('restocking.summary.longestLeadTime') }}</div>
          <div class="stat-value">{{ t('restocking.summary.days', { count: maxLeadTime }) }}</div>
        </div>
      </div>

      <div class="card">
        <div class="card-header">
          <h3 class="card-title">{{ t('restocking.recommendedItems') }}</h3>
          <button
            type="button"
            class="place-order-btn"
            :disabled="recommended.length === 0 || submitting || placedOrder !== null"
            @click="placeOrder"
          >
            {{ submitting ? t('restocking.placingOrder') : t('restocking.placeOrder') }}
          </button>
        </div>

        <div v-if="orderError" class="error">{{ orderError }}</div>
        <div v-if="placedOrder" class="success-message">
          {{ t('restocking.orderSuccess', { orderNumber: placedOrder.order_number, date: formatDate(placedOrder.expected_delivery) }) }}
          <router-link to="/orders">{{ t('restocking.viewOrders') }}</router-link>
        </div>

        <div v-if="recommended.length === 0" class="empty-state">
          {{ t('restocking.empty') }}
        </div>
        <div v-else class="table-container">
          <table>
            <thead>
              <tr>
                <th>{{ t('restocking.table.item') }}</th>
                <th>{{ t('restocking.table.trend') }}</th>
                <th>{{ t('restocking.table.quantity') }}</th>
                <th>{{ t('restocking.table.unitCost') }}</th>
                <th>{{ t('restocking.table.lineTotal') }}</th>
                <th>{{ t('restocking.table.leadTime') }}</th>
              </tr>
            </thead>
            <tbody>
              <tr v-for="rec in recommended" :key="rec.item_sku">
                <td>
                  <strong>{{ rec.item_name }}</strong>
                  <div class="sku">{{ rec.item_sku }}</div>
                </td>
                <td>
                  <span :class="['badge', rec.trend]">{{ t(`trends.${rec.trend}`) }}</span>
                </td>
                <td>{{ rec.quantity }}</td>
                <td>{{ formatCurrencyCents(rec.unit_cost) }}</td>
                <td><strong>{{ formatCurrencyCents(rec.line_total) }}</strong></td>
                <td>{{ rec.lead_time_days }}</td>
              </tr>
            </tbody>
          </table>
        </div>
      </div>
    </div>
  </div>
</template>

<script>
import { ref, computed, watch, onMounted } from 'vue'
import { api } from '../api'
import { useI18n } from '../composables/useI18n'
import { formatCurrency as formatCurrencyUtil, formatCurrencyWithDecimals } from '../utils/currency'

export default {
  name: 'Restocking',
  setup() {
    const { t, currentCurrency, currentLocale } = useI18n()
    const loading = ref(true)
    const error = ref(null)
    const forecasts = ref([])
    const budget = ref(0)
    const submitting = ref(false)
    const orderError = ref(null)
    const placedOrder = ref(null)

    // Items that are not falling in demand and need more stock
    const candidates = computed(() => {
      return forecasts.value
        .filter(f => f.trend !== 'decreasing')
        .map(f => ({ ...f, gap: f.forecasted_demand - f.current_demand }))
        .filter(f => f.gap > 0)
    })

    // Increasing trend first, then largest gap first
    const sortedCandidates = computed(() => {
      return [...candidates.value].sort((a, b) => {
        const aInc = a.trend === 'increasing' ? 0 : 1
        const bInc = b.trend === 'increasing' ? 0 : 1
        if (aInc !== bInc) return aInc - bInc
        return b.gap - a.gap
      })
    })

    // Slider upper bound: cost of all candidates, rounded up to next 100
    const maxBudget = computed(() => {
      const total = candidates.value.reduce((sum, c) => sum + c.gap * c.unit_cost, 0)
      return Math.ceil(total / 100) * 100
    })

    // Greedy: take each item that still fits, skip the ones that do not
    const recommended = computed(() => {
      let remaining = budget.value
      const result = []
      for (const item of sortedCandidates.value) {
        const lineTotal = item.gap * item.unit_cost
        if (lineTotal <= remaining) {
          result.push({
            item_sku: item.item_sku,
            item_name: item.item_name,
            trend: item.trend,
            quantity: item.gap,
            unit_cost: item.unit_cost,
            line_total: lineTotal,
            lead_time_days: item.lead_time_days
          })
          remaining -= lineTotal
        }
      }
      return result
    })

    const totalCost = computed(() => recommended.value.reduce((sum, r) => sum + r.line_total, 0))
    const remainingBudget = computed(() => budget.value - totalCost.value)
    const maxLeadTime = computed(() => Math.max(0, ...recommended.value.map(r => r.lead_time_days)))

    const formatCurrency = (value) => formatCurrencyUtil(value, currentCurrency.value)
    const formatCurrencyCents = (value) => formatCurrencyWithDecimals(value, currentCurrency.value, 2)

    const formatDate = (isoString) => {
      const date = new Date(isoString)
      if (isNaN(date.getTime())) return isoString
      return date.toLocaleDateString(currentLocale.value === 'ja' ? 'ja-JP' : 'en-US', {
        year: 'numeric',
        month: 'short',
        day: 'numeric'
      })
    }

    const loadForecasts = async () => {
      try {
        loading.value = true
        error.value = null
        forecasts.value = await api.getDemandForecasts()
        budget.value = Math.round(maxBudget.value / 2 / 100) * 100
      } catch (err) {
        error.value = t('restocking.loadError')
        console.error('Load error:', err)
      } finally {
        loading.value = false
      }
    }

    // A new budget means a new recommendation: clear the previous result and allow ordering again
    watch(budget, () => {
      placedOrder.value = null
      orderError.value = null
    })

    const placeOrder = async () => {
      if (recommended.value.length === 0 || submitting.value || placedOrder.value) return
      try {
        submitting.value = true
        orderError.value = null
        placedOrder.value = null
        placedOrder.value = await api.createRestockingOrder({
          budget: budget.value,
          items: recommended.value.map(r => ({ item_sku: r.item_sku, quantity: r.quantity }))
        })
      } catch (err) {
        orderError.value = err.response?.data?.detail || t('restocking.orderError')
      } finally {
        submitting.value = false
      }
    }

    onMounted(loadForecasts)

    return {
      t,
      loading,
      error,
      budget,
      maxBudget,
      recommended,
      totalCost,
      remainingBudget,
      maxLeadTime,
      submitting,
      orderError,
      placedOrder,
      formatCurrency,
      formatCurrencyCents,
      formatDate,
      placeOrder
    }
  }
}
</script>

<style scoped>
.budget-row {
  display: flex;
  align-items: center;
  gap: 1.5rem;
}

.budget-slider {
  flex: 1;
  accent-color: #475569;
}

.budget-amount {
  font-size: 2rem;
  font-weight: 700;
  color: #0f172a;
  letter-spacing: -0.025em;
  min-width: 10rem;
  text-align: right;
}

.budget-range {
  display: flex;
  justify-content: space-between;
  margin-top: 0.25rem;
  font-size: 0.75rem;
  color: #64748b;
  padding-right: 11.5rem;
}

.stat-note {
  margin-top: 0.375rem;
  font-size: 0.813rem;
  color: #64748b;
}

.sku {
  font-size: 0.75rem;
  color: #64748b;
}

.place-order-btn {
  background: #1e293b;
  color: white;
  border: none;
  border-radius: 6px;
  padding: 0.5rem 1.25rem;
  font-size: 0.875rem;
  font-weight: 600;
  cursor: pointer;
  transition: background 0.15s ease;
}

.place-order-btn:hover:not(:disabled) {
  background: #0f172a;
}

.place-order-btn:disabled {
  background: #cbd5e1;
  cursor: not-allowed;
}

.success-message {
  background: #ecfdf5;
  border: 1px solid #a7f3d0;
  color: #065f46;
  padding: 1rem;
  border-radius: 8px;
  margin: 0 0 1rem;
  font-size: 0.938rem;
}

.success-message a {
  margin-left: 0.5rem;
  color: #065f46;
  font-weight: 600;
  text-decoration: underline;
}

.empty-state {
  text-align: center;
  padding: 2rem;
  color: #64748b;
  font-size: 0.938rem;
}
</style>
